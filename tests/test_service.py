import asyncio

from app.csv_parser import HospitalRow
from app.schemas import BatchStatus


def make_rows(count):
    return [HospitalRow(i, f"H{i}", f"{i} Main St", None) for i in range(1, count + 1)]


async def run(service, count=3):
    batch = service.start(make_rows(count))
    await service.wait(batch)
    return batch


async def test_creates_and_activates(service, directory):
    batch = await run(service)
    result = batch.to_result()

    assert result.status == BatchStatus.COMPLETED
    assert result.batch_activated
    assert (result.processed_hospitals, result.failed_hospitals) == (3, 0)
    assert {h.status.value for h in result.hospitals} == {"created_and_activated"}
    assert all(h["active"] for h in directory.hospitals)


async def test_retries_server_errors(service, directory):
    directory.failures["H1"] = [503]
    directory.failures["H2"] = [429, "timeout"]
    batch = await run(service)

    assert batch.status == BatchStatus.COMPLETED
    assert len(directory.hospitals) == 3


async def test_timeout_after_save_does_not_duplicate(service, directory):
    directory.failures["H2"] = ["timeout_after_save"]
    batch = await run(service)

    assert batch.status == BatchStatus.COMPLETED
    assert directory.calls.count("H2") == 1
    assert len(directory.hospitals) == 3


async def test_finds_hospital_saved_on_last_attempt(service, directory):
    directory.failures["H2"] = [500, 500, "timeout_after_save"]
    batch = await run(service)

    assert batch.status == BatchStatus.COMPLETED
    assert len(directory.hospitals) == 3


async def test_does_not_resend_when_check_fails(service, directory):
    directory.failures["H2"] = ["timeout_after_save"]
    directory.failures["list"] = [500, 500, 500]
    batch = await run(service)

    assert batch.status == BatchStatus.INCOMPLETE
    assert directory.calls.count("H2") == 1


async def test_partial_failure_is_not_activated(service, directory):
    directory.failures["H2"] = [400]
    result = (await run(service)).to_result()

    assert result.status == BatchStatus.INCOMPLETE
    assert (result.processed_hospitals, result.failed_hospitals) == (2, 1)
    assert result.hospitals[1].error == "Directory returned 400"
    assert directory.calls.count("H2") == 1
    assert "activate" not in directory.calls


async def test_resume_sends_only_failed_rows(service, directory):
    directory.failures["H2"] = [400]
    batch = await run(service)
    directory.calls.clear()

    service.resume(batch)
    await service.wait(batch)

    assert batch.status == BatchStatus.COMPLETED
    assert directory.calls == ["list", "H2", "activate"]
    assert batch.to_result().hospitals[1].error is None


async def test_resume_after_activation_failure(service, directory):
    directory.failures["activate"] = [500, 500, 500]
    batch = await run(service)

    assert batch.status == BatchStatus.INCOMPLETE
    assert batch.to_result().processed_hospitals == 3
    assert batch.activation_error == "Directory returned 500"

    directory.calls.clear()
    service.resume(batch)
    await service.wait(batch)

    assert batch.status == BatchStatus.COMPLETED
    assert batch.activation_error is None
    assert directory.calls == ["list", "activate"]


async def test_activation_timeout_after_save(service, directory):
    directory.failures["activate"] = ["timeout_after_save"]
    batch = await run(service)

    assert batch.status == BatchStatus.COMPLETED
    assert directory.calls.count("activate") == 1


async def test_resume_when_activation_already_went_through(service, directory):
    directory.failures["activate"] = ["timeout_after_save"]
    directory.failures["list"] = [500, 500]
    batch = await run(service)
    assert batch.status == BatchStatus.INCOMPLETE

    service.resume(batch)
    await service.wait(batch)

    assert batch.status == BatchStatus.COMPLETED
    assert batch.activation_error is None


async def test_resume_recreates_rows_the_directory_lost(service, directory):
    directory.failures["activate"] = [400]
    batch = await run(service)
    directory.hospitals.clear()

    service.resume(batch)
    await service.wait(batch)

    assert batch.status == BatchStatus.COMPLETED
    assert len(directory.hospitals) == 3


async def test_concurrency_limit_is_shared_by_batches(service, directory):
    directory.delay = 0.01
    await asyncio.gather(run(service, 20), run(service, 20))

    assert directory.max_in_flight == 5


async def test_batch_survives_client_disconnect(service, directory):
    directory.delay = 0.01
    batch = service.start(make_rows(3))
    waiter = asyncio.create_task(service.wait(batch))
    await asyncio.sleep(0)
    waiter.cancel()
    await service.finish_running()

    assert batch.status == BatchStatus.COMPLETED


async def test_drops_oldest_finished_batches(service):
    service._max_stored_batches = 2
    batches = [await run(service, 1) for _ in range(3)]

    assert [service.get(b.id) is not None for b in batches] == [False, True, True]

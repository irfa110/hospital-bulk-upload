from uuid import uuid4

CSV = "name,address,phone\nCity,1 Main St,555\nApollo,2 Hill Rd,\n"


def upload(text=CSV):
    return {"file": ("hospitals.csv", text, "text/csv")}


async def test_bulk_response(api):
    response = await api.post("/hospitals/bulk", files=upload())
    body = response.json()

    assert response.status_code == 200
    assert body.pop("batch_id")
    assert body.pop("processing_time_seconds") >= 0
    ids = {h.pop("hospital_id") for h in body["hospitals"]}
    assert ids == {1, 2}
    assert body == {
        "status": "completed",
        "total_hospitals": 2,
        "processed_hospitals": 2,
        "failed_hospitals": 0,
        "batch_activated": True,
        "hospitals": [
            {"row": 1, "name": "City", "status": "created_and_activated"},
            {"row": 2, "name": "Apollo", "status": "created_and_activated"},
        ],
    }


async def test_invalid_csv_creates_nothing(api, directory):
    text = "name,address\nCity,Rd\n,Rd\n"
    response = await api.post("/hospitals/bulk", files=upload(text))

    assert response.status_code == 422
    assert response.json()["detail"] == [{"row": 2, "message": "name cannot be blank"}]
    assert directory.calls == []


async def test_missing_file(api):
    assert (await api.post("/hospitals/bulk")).status_code == 422


async def test_file_too_large(api):
    response = await api.post("/hospitals/bulk", files=upload("x" * 1_000_001))

    assert response.status_code == 413


async def test_validate(api, directory):
    good = await api.post("/hospitals/bulk/validate", files=upload())
    bad = await api.post("/hospitals/bulk/validate", files=upload("name\nCity\n"))

    assert good.json() == {"valid": True, "total_rows": 2, "errors": []}
    assert bad.status_code == 200
    assert bad.json()["valid"] is False
    assert directory.calls == []


async def test_background_progress(api, service, directory):
    directory.delay = 0.02
    response = await api.post("/hospitals/bulk?background=true", files=upload())
    url = f"/hospitals/bulk/{response.json()['batch_id']}"

    assert response.status_code == 202
    assert (await api.get(url)).json()["status"] == "processing"
    assert (await api.post(f"{url}/resume")).status_code == 409

    await service.finish_running()
    assert (await api.get(url)).json()["status"] == "completed"


async def test_resume(api, directory):
    directory.failures["City"] = [400]
    first = (await api.post("/hospitals/bulk", files=upload())).json()
    url = f"/hospitals/bulk/{first['batch_id']}/resume"

    assert first["status"] == "incomplete"
    assert (await api.post(url)).json()["status"] == "completed"

    calls = len(directory.calls)
    assert (await api.post(url)).json()["status"] == "completed"
    assert len(directory.calls) == calls


async def test_unknown_batch(api):
    url = f"/hospitals/bulk/{uuid4()}"

    assert (await api.get(url)).status_code == 404
    assert (await api.post(f"{url}/resume")).status_code == 404


async def test_health(api):
    assert (await api.get("/health")).json() == {"status": "ok"}

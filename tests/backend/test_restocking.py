"""
Tests for the restocking order endpoints.
"""
import pytest

import mock_data


@pytest.fixture(autouse=True)
def reset_restocking_orders():
    """Orders live in module-level state shared by the whole session: clear it around each test."""
    mock_data.restocking_orders.clear()
    yield
    mock_data.restocking_orders.clear()


def _stock(client, sku):
    items = client.get("/api/inventory").json()
    return next(i for i in items if i["sku"] == sku)


class TestCreateRestockingOrder:
    def test_create_order_recomputes_totals_and_lead_time(self, client):
        wdg = _stock(client, "WDG-001")
        mtr = _stock(client, "MTR-304")
        payload = {
            "budget": 100000,
            "items": [{"sku": "WDG-001", "quantity": 10}, {"sku": "MTR-304", "quantity": 2}],
        }
        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 201
        data = response.json()
        assert data["total"] == round(wdg["unit_cost"] * 10 + mtr["unit_cost"] * 2, 2)
        # Order lead time is the slowest line
        assert data["lead_time_days"] == max(wdg["lead_time_days"], mtr["lead_time_days"])
        assert data["status"] == "Submitted"
        assert len(data["items"]) == 2
        assert data["expected_delivery_date"] > data["submitted_date"][:10]

    def test_empty_items_rejected(self, client):
        response = client.post("/api/restocking-orders", json={"budget": 1000, "items": []})
        assert response.status_code == 400

    @pytest.mark.parametrize("quantity", [0, -5])
    def test_non_positive_quantity_rejected(self, client, quantity):
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 1000, "items": [{"sku": "WDG-001", "quantity": quantity}]},
        )
        assert response.status_code == 400

    def test_unknown_sku_rejected(self, client):
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 1000, "items": [{"sku": "NOPE-000", "quantity": 1}]},
        )
        assert response.status_code == 400

    def test_total_over_budget_rejected(self, client):
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 1, "items": [{"sku": "MTR-304", "quantity": 5}]},
        )
        assert response.status_code == 400
        assert mock_data.restocking_orders == []

    def test_missing_fields_return_422(self, client):
        assert client.post("/api/restocking-orders", json={}).status_code == 422


class TestGetRestockingOrders:
    def test_empty_by_default(self, client):
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_most_recent_first(self, client):
        for sku in ("WDG-001", "BRG-102"):
            client.post(
                "/api/restocking-orders",
                json={"budget": 100000, "items": [{"sku": sku, "quantity": 1}]},
            )
        data = client.get("/api/restocking-orders").json()
        assert [o["items"][0]["sku"] for o in data] == ["BRG-102", "WDG-001"]
        assert data[0]["id"] != data[1]["id"]


class TestRestockingValidation:
    @pytest.mark.parametrize("budget", [-1, -0.01])
    def test_negative_budget_rejected(self, client, budget):
        response = client.post(
            "/api/restocking-orders",
            json={"budget": budget, "items": [{"sku": "WDG-001", "quantity": 1}]},
        )
        assert response.status_code == 422
        assert mock_data.restocking_orders == []

    @pytest.mark.parametrize("raw_budget", ["NaN", "Infinity", "-Infinity"])
    def test_non_finite_budget_rejected(self, client, raw_budget):
        # Python's json accepts these literals, so send the raw body to simulate a hostile client
        body = '{"budget": %s, "items": [{"sku": "WDG-001", "quantity": 1}]}' % raw_budget
        response = client.post(
            "/api/restocking-orders", content=body, headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 422
        assert mock_data.restocking_orders == []

    def test_duplicate_sku_rejected(self, client):
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 100000, "items": [
                {"sku": "WDG-001", "quantity": 1}, {"sku": "WDG-001", "quantity": 2}]},
        )
        assert response.status_code == 400
        assert "Duplicate" in response.json()["detail"]
        assert mock_data.restocking_orders == []

    def test_quantity_upper_bound(self, client):
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 1e12, "items": [{"sku": "WDG-001", "quantity": 100001}]},
        )
        assert response.status_code == 400

    def test_zero_budget_cannot_buy_anything(self, client):
        response = client.post(
            "/api/restocking-orders",
            json={"budget": 0, "items": [{"sku": "WDG-001", "quantity": 1}]},
        )
        assert response.status_code == 400


class TestRestockingIdsAndTimestamps:
    def test_ids_unique_under_concurrency(self, client):
        from concurrent.futures import ThreadPoolExecutor

        def submit(_):
            return client.post(
                "/api/restocking-orders",
                json={"budget": 100000, "items": [{"sku": "WDG-001", "quantity": 1}]},
            ).json()["id"]

        with ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(submit, range(24)))
        assert len(set(ids)) == 24
        assert len(mock_data.restocking_orders) == 24

    def test_ids_not_reused_after_list_shrinks(self, client):
        first = client.post(
            "/api/restocking-orders",
            json={"budget": 100000, "items": [{"sku": "WDG-001", "quantity": 1}]},
        ).json()["id"]
        mock_data.restocking_orders.clear()
        second = client.post(
            "/api/restocking-orders",
            json={"budget": 100000, "items": [{"sku": "WDG-001", "quantity": 1}]},
        ).json()["id"]
        assert first != second

    def test_submitted_date_has_timezone(self, client):
        from datetime import datetime

        data = client.post(
            "/api/restocking-orders",
            json={"budget": 100000, "items": [{"sku": "WDG-001", "quantity": 1}]},
        ).json()
        assert datetime.fromisoformat(data["submitted_date"]).utcoffset() is not None

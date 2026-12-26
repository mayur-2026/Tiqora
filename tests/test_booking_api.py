import hashlib
import hmac
import json
import time
import uuid
from datetime import datetime, timedelta, timezone
import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from app.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.models.booking import Hold
from app.models.user import User
from app.services.inventory import expire_stale_holds
from app.services.security import hash_password


@pytest.fixture()
def test_db(tmp_path):
    db_file = tmp_path / "test_tiqora.db"
    engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestingSessionLocal
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.fixture()
def client(test_db):
    return TestClient(app)


def _create_admin_headers(client: TestClient, SessionLocal) -> dict[str, str]:
    with SessionLocal() as db:
        admin = User(
            display_name="Zivva Admin",
            email="admin@zivva.in",
            phone="+919999900000",
            password_hash=hash_password("adminpass123"),
            role="ADMIN",
            is_verified=True,
        )
        db.add(admin)
        db.commit()
    res = client.post(
        "/api/v1/admin/auth/login", json={"email": "admin@zivva.in", "password": "adminpass123"}
    )
    assert res.status_code == 200
    token = res.json()["accessToken"]
    return {"Authorization": f"Bearer {token}"}


def _create_customer_headers(
    client: TestClient, SessionLocal, email="cust@zivva.in", phone="+919888877777"
) -> tuple[dict[str, str], str]:
    res = client.post(
        "/api/v1/auth/register",
        json={
            "displayName": "Customer One",
            "email": email,
            "phone": phone,
            "password": "password123",
        },
    )
    assert res.status_code == 201
    data = res.json()
    return {"Authorization": f"Bearer {data['accessToken']}"}, data["user"]["id"]


def test_health_and_admin_guard(client, test_db):
    assert client.get("/health").status_code == 200
    zivva_res = client.get("/.well-known/zivva.json")
    assert zivva_res.status_code == 200
    assert zivva_res.json()["site_id"] == "site_2fO76Hy1PR2N5MnT"
    assert zivva_res.json()["verification"] == "zvc_ky2ucUPmeerbL-bAdhJsmjEtA9YEJF1o"
    cust_headers, _ = _create_customer_headers(client, test_db)
    assert client.get("/api/v1/auth/me", headers=cust_headers).status_code == 200
    assert client.get("/api/v1/admin/dashboard", headers=cust_headers).status_code == 403


def test_email_password_register_and_login_flow(client, test_db):
    reg_res = client.post(
        "/api/v1/auth/register",
        json={"email": "viewer@zivva.in", "password": "password123"},
    )
    assert reg_res.status_code == 201
    assert reg_res.json()["user"]["email"] == "viewer@zivva.in"
    assert reg_res.json()["user"]["displayName"] == "viewer"
    assert reg_res.json()["user"]["role"] == "CUSTOMER"

    # Duplicate email returns 409
    dup_res = client.post(
        "/api/v1/auth/register",
        json={"email": "viewer@zivva.in", "password": "password123"},
    )
    assert dup_res.status_code == 409

    # Wrong password returns 401
    bad_login = client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@zivva.in", "password": "wrongpassword"},
    )
    assert bad_login.status_code == 401

    # Valid email + password login succeeds and sets refresh cookie
    login_res = client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@zivva.in", "password": "password123"},
    )
    assert login_res.status_code == 200
    assert login_res.json()["user"]["email"] == "viewer@zivva.in"
    assert client.post("/api/v1/auth/refresh").status_code == 200

    # OTP endpoints are removed
    assert client.post("/api/v1/auth/send-otp", json={"phone": "+919123456789"}).status_code == 404
    assert client.post("/api/v1/auth/send-email-otp", json={"email": "viewer@zivva.in"}).status_code == 404


def test_isolated_admin_auth_and_catalog_seed(client, test_db):
    from app.seed import seed_catalog

    # Customer registers via /api/v1/auth/register -> cannot log in at /api/v1/admin/auth/login
    cust_reg = client.post(
        "/api/v1/auth/register",
        json={"email": "buyer@zivva.in", "password": "password123"},
    )
    assert cust_reg.status_code == 201
    assert cust_reg.json()["user"]["role"] == "CUSTOMER"

    cust_as_admin = client.post(
        "/api/v1/admin/auth/login",
        json={"email": "buyer@zivva.in", "password": "password123"},
    )
    assert cust_as_admin.status_code == 401

    # Isolated Admin signup & login (works cleanly even with same email or dedicated email)
    admin_reg = client.post(
        "/api/v1/admin/auth/register",
        json={"email": "buyer@zivva.in", "password": "adminpass123"},
    )
    assert admin_reg.status_code == 201
    assert admin_reg.json()["user"]["role"] == "ADMIN"
    admin_token = admin_reg.json()["accessToken"]
    assert client.get(
        "/api/v1/admin/auth/me", headers={"Authorization": f"Bearer {admin_token}"}
    ).status_code == 200
    # Admin token cannot access customer /auth/me
    assert client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {admin_token}"}
    ).status_code == 403
    assert client.post("/api/v1/admin/auth/refresh").status_code == 200
    assert client.post("/api/v1/admin/auth/logout").status_code == 204

    with test_db() as db:
        first_seed = seed_catalog(db)
        assert first_seed["venues"] == 21
        assert first_seed["events"] == 38
        assert first_seed["shows"] == 38
        second_seed = seed_catalog(db)
        assert second_seed == {"venues": 0, "events": 0, "shows": 0}

    # Verify all 7 US cities and categories work
    for us_city in ["New York", "Los Angeles", "Chicago", "Austin", "Miami", "San Francisco", "Seattle"]:
        city_events = client.get("/api/v1/events", params={"city": us_city.lower()}).json()
        assert len(city_events) >= 4
        assert {e["category"] for e in city_events} == {"movies", "shows", "events", "concerts"}

    all_events = client.get("/api/v1/events", params={"city": "all"}).json()
    assert len(all_events) == 38

    jazz_search = client.get("/api/v1/events", params={"search": "chicago"}).json()
    assert any(e["city"] == "Chicago" for e in jazz_search)

    austin_venues = client.get("/api/v1/venues", params={"city": "austin"}).json()
    assert len(austin_venues) == 3


def test_supabase_jwt_verification_and_sync(client, test_db, monkeypatch):
    from app.services import security as sec_mod

    monkeypatch.setattr(sec_mod.settings, "SUPABASE_JWT_SECRET", "sb-test-jwt-secret-32-chars-min")
    sb_uid = str(uuid.uuid4())
    sb_token = jwt.encode(
        {
            "sub": sb_uid,
            "aud": "authenticated",
            "email": "sbuser@zivva.in",
            "user_metadata": {"display_name": "Supabase Guest", "phone": "+919000011111"},
            "exp": int(time.time()) + 3600,
        },
        "sb-test-jwt-secret-32-chars-min",
        algorithm="HS256",
    )

    me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {sb_token}"})
    assert me_res.status_code == 200
    assert me_res.json()["id"] == sb_uid
    assert me_res.json()["email"] == "sbuser@zivva.in"
    assert me_res.json()["displayName"] == "Supabase Guest"
    assert me_res.json()["role"] == "CUSTOMER"


def test_end_to_end_admin_hold_stripe_idempotency_qr_and_cancel(client, test_db, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "STRIPE_SECRET_KEY", "sk_test_mock_secret")
    monkeypatch.setattr(settings, "STRIPE_PUBLISHABLE_KEY", "pk_test_mock_pub")
    monkeypatch.setattr(settings, "STRIPE_WEBHOOK_SECRET", "whsec_test_secret")

    class FakeResponse:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload

        def json(self):
            return self._payload

    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kwargs: FakeResponse(
            200,
            {"id": "cs_test_123", "url": "https://checkout.stripe.com/c/pay/cs_test_123"},
        ),
    )
    monkeypatch.setattr(
        httpx,
        "get",
        lambda url, **kwargs: FakeResponse(
            200,
            {
                "id": "cs_test_123",
                "payment_status": "paid",
                "payment_intent": "pi_stripe_999",
            },
        ),
    )

    admin_headers = _create_admin_headers(client, test_db)
    cust_headers, _ = _create_customer_headers(client, test_db)

    # 1. Admin creates Venue -> Event -> Show
    v_res = client.post(
        "/api/v1/admin/venues",
        headers=admin_headers,
        json={"name": "AMC Lincoln Square 13", "city": "New York", "capacity": 4},
    )
    assert v_res.status_code == 201
    venue_id = v_res.json()["id"]

    e_res = client.post(
        "/api/v1/admin/events",
        headers=admin_headers,
        json={"title": "Midnight Horizon", "category": "movies", "city": "New York", "status": "published"},
    )
    assert e_res.status_code == 201
    event_id = e_res.json()["id"]

    s_res = client.post(
        "/api/v1/admin/shows",
        headers=admin_headers,
        json={
            "eventId": event_id,
            "venueId": venue_id,
            "date": "2026-12-10",
            "startTime": "19:00",
            "endTime": "21:30",
            "inventoryModel": "assigned",
            "status": "published",
            "seatMap": [
                {"id": "A1", "row": "A", "number": 1, "section": "Recliner", "price": 32},
                {"id": "A2", "row": "A", "number": 2, "section": "Recliner", "price": 32},
                {"id": "B1", "row": "B", "number": 1, "section": "Classic", "price": 18},
            ],
        },
    )
    assert s_res.status_code == 201
    show_id = s_res.json()["id"]

    # Overlapping show is rejected
    overlap_res = client.post(
        "/api/v1/admin/shows",
        headers=admin_headers,
        json={
            "eventId": event_id,
            "venueId": venue_id,
            "date": "2026-12-10",
            "startTime": "20:00",
            "endTime": "22:00",
            "inventoryModel": "assigned",
            "status": "published",
            "seatMap": [],
        },
    )
    assert overlap_res.status_code == 409

    # 2. Customer holds A1 -> second customer gets 409
    hold_res = client.post(
        "/api/v1/holds",
        headers=cust_headers,
        json={"showId": show_id, "selection": {"seatIds": ["A1", "A2"], "quantities": {}}},
    )
    assert hold_res.status_code == 201
    hold_id = hold_res.json()["id"]
    assert hold_res.json()["price"]["subtotal"] == 64
    assert hold_res.json()["price"]["convenienceFee"] == 6
    assert hold_res.json()["price"]["gst"] == 1
    assert hold_res.json()["price"]["total"] == 71

    conflict_res = client.post(
        "/api/v1/holds",
        json={"showId": show_id, "selection": {"seatIds": ["A1"], "quantities": {}}},
    )
    assert conflict_res.status_code == 409

    # 3. Create Stripe Checkout session -> verify -> duplicate webhook idempotency
    session_res = client.post(
        "/api/v1/payments/create-session",
        headers=cust_headers,
        json={"holdId": hold_id},
    )
    assert session_res.status_code == 200
    session_data = session_res.json()
    assert session_data["sessionId"] == "cs_test_123"
    assert session_data["currency"] == "usd"
    booking_id = session_data["bookingId"]

    v1 = client.post(
        "/api/v1/payments/verify",
        headers=cust_headers,
        json={"bookingId": booking_id, "sessionId": "cs_test_123"},
    )
    assert v1.status_code == 200
    assert v1.json()["status"] == "confirmed"
    assert len(v1.json()["tickets"]) == 2
    qr_token = v1.json()["tickets"][0]["qrToken"]

    # Duplicate webhook must NOT create a second booking or second ticket
    wh_body = json.dumps(
        {
            "type": "checkout.session.completed",
            "data": {
                "object": {
                    "id": "cs_test_123",
                    "payment_intent": "pi_stripe_999",
                    "payment_status": "paid",
                }
            },
        }
    ).encode("utf-8")
    ts = str(int(time.time()))
    signed_payload = f"{ts}.".encode("utf-8") + wh_body
    v1_sig = hmac.new(b"whsec_test_secret", signed_payload, hashlib.sha256).hexdigest()
    wh_res = client.post(
        "/api/v1/payments/webhook",
        content=wh_body,
        headers={"Stripe-Signature": f"t={ts},v1={v1_sig}"},
    )
    assert wh_res.status_code == 200
    assert len(client.get("/api/v1/bookings", headers=cust_headers).json()) == 1

    # 4. QR validation works once, rejects second scan
    qr_ok = client.post(
        "/api/v1/tickets/validate",
        headers=admin_headers,
        json={"qrToken": qr_token, "markUsed": True},
    )
    assert qr_ok.status_code == 200
    assert qr_ok.json()["status"] == "used"
    qr_again = client.post(
        "/api/v1/tickets/validate",
        headers=admin_headers,
        json={"qrToken": qr_token, "markUsed": True},
    )
    assert qr_again.status_code == 409

    # 5. Cancel & refund releases seat A1 back to AVAILABLE and prevents double refund
    cancel_res = client.post(f"/api/v1/bookings/{booking_id}/cancel", headers=cust_headers)
    assert cancel_res.status_code == 200
    assert cancel_res.json()["status"] == "refunded"
    assert client.post(f"/api/v1/bookings/{booking_id}/cancel", headers=cust_headers).status_code == 409

    seats_after = client.get(f"/api/v1/shows/{show_id}/seats").json()
    assert next(s for s in seats_after if s["id"] == "A1")["status"] == "AVAILABLE"


def test_expired_hold_cleanup_worker(client, test_db):
    admin_headers = _create_admin_headers(client, test_db)
    v_res = client.post(
        "/api/v1/admin/venues",
        headers=admin_headers,
        json={"name": "Hall 1", "city": "Austin", "capacity": 10},
    )
    e_res = client.post(
        "/api/v1/admin/events",
        headers=admin_headers,
        json={"title": "Jazz Night", "category": "concerts", "city": "Austin", "status": "published"},
    )
    s_res = client.post(
        "/api/v1/admin/shows",
        headers=admin_headers,
        json={
            "eventId": e_res.json()["id"],
            "venueId": v_res.json()["id"],
            "date": "2026-12-12",
            "startTime": "20:00",
            "endTime": "22:00",
            "inventoryModel": "general",
            "status": "published",
            "ticketTypes": [{"name": "VIP", "price": 75, "totalQuantity": 5}],
        },
    )
    show = s_res.json()
    tt_id = show["ticketTypes"][0]["id"]

    hold = client.post(
        "/api/v1/holds",
        json={"showId": show["id"], "selection": {"seatIds": [], "quantities": {tt_id: 2}}},
    ).json()

    with test_db() as db:
        hold_row = db.get(Hold, uuid.UUID(hold["id"]))
        hold_row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        db.commit()
        cleaned = expire_stale_holds(db)
        db.commit()
        assert cleaned == 1

    refreshed_tt = client.get(f"/api/v1/shows/{show['id']}/ticket-types").json()[0]
    assert refreshed_tt["heldQuantity"] == 0


def test_partner_booking_confirm_and_status(client, test_db, monkeypatch):
    from app.services import security as security_service

    monkeypatch.setattr(security_service.settings, "PARTNER_API_KEY", "zva_test_partner_key")

    admin_headers = _create_admin_headers(client, test_db)
    v_res = client.post(
        "/api/v1/admin/venues",
        headers=admin_headers,
        json={"name": "Lincoln Center", "city": "New York", "capacity": 20},
    )
    e_res = client.post(
        "/api/v1/admin/events",
        headers=admin_headers,
        json={"title": "Brooklyn Indie Live", "category": "concerts", "city": "New York", "status": "published"},
    )
    event_id = e_res.json()["id"]
    s_res = client.post(
        "/api/v1/admin/shows",
        headers=admin_headers,
        json={
            "eventId": event_id,
            "venueId": v_res.json()["id"],
            "date": "2026-12-20",
            "startTime": "19:30",
            "endTime": "22:00",
            "inventoryModel": "general",
            "status": "published",
            "ticketTypes": [{"name": "GA", "price": 50, "totalQuantity": 10}],
        },
    )
    show = s_res.json()
    tt_id = show["ticketTypes"][0]["id"]

    # Missing or invalid API key is rejected
    assert client.post("/api/v1/bookings/confirm", json={"eventId": event_id}).status_code == 401
    assert (
        client.post(
            "/api/v1/bookings/confirm",
            headers={"X-API-Key": "wrong-key"},
            json={"eventId": event_id},
        ).status_code
        == 401
    )

    # 1. Two-step confirm via holdId + Idempotency-Key (using Bearer auth)
    hold = client.post(
        "/api/v1/holds",
        json={"showId": show["id"], "selection": {"seatIds": [], "quantities": {tt_id: 2}}},
    ).json()
    confirm_res = client.post(
        "/api/v1/bookings/confirm",
        headers={"Authorization": "Bearer zva_test_partner_key", "Idempotency-Key": "zivva-idem-1"},
        json={"holdId": hold["id"]},
    )
    assert confirm_res.status_code == 201
    booking = confirm_res.json()
    assert booking["status"] == "confirmed"
    assert booking["paymentStatus"] == "paid"
    assert booking["total_cents"] == booking["price"]["total"] * 100
    assert len(booking["tickets"]) == 2

    # Idempotent replay returns identical booking without deducting extra tickets
    replay = client.post(
        "/api/v1/bookings/confirm",
        headers={"X-API-Key": "zva_test_partner_key", "Idempotency-Key": "zivva-idem-1"},
        json={"holdId": hold["id"]},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == booking["id"]

    # Partner can also fetch booking status via X-API-Key
    status_res = client.get(
        f"/api/v1/bookings/{booking['id']}",
        headers={"X-API-Key": "zva_test_partner_key"},
    )
    assert status_res.status_code == 200
    assert status_res.json()["reference"] == booking["reference"]

    # 2. Direct single-call confirm by eventId + quantity
    direct_res = client.post(
        "/api/v1/bookings/confirm",
        headers={"X-API-Key": "zva_test_partner_key", "Idempotency-Key": "zivva-idem-2"},
        json={"eventId": event_id, "quantity": 1},
    )
    assert direct_res.status_code == 201
    assert direct_res.json()["status"] == "confirmed"
    assert len(direct_res.json()["tickets"]) == 1

    tt_after = client.get(f"/api/v1/shows/{show['id']}/ticket-types").json()[0]
    assert tt_after["soldQuantity"] == 3
    assert tt_after["heldQuantity"] == 0

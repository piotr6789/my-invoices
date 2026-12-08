"""Saving: stored before the browser is answered, typed values kept, an outcome always shown."""

from typing import Any

from fastapi.testclient import TestClient

from myinvoices.db.tax_repositories import PayeeAccountRepository

ACCOUNTS = {"zus": "PL00 1111", "income_tax": "PL00 2222", "vat7": "PL00 3333"}


def test_a_save_is_committed_before_the_response_leaves(client: TestClient) -> None:
    app: Any = client.app
    stored: list[int] = []

    async def spy(scope: Any, receive: Any, send: Any) -> None:
        async def check(message: Any) -> None:
            if message["type"] == "http.response.start":
                with app.state.session_factory() as session:
                    stored.append(len(PayeeAccountRepository(session).all()))
            await send(message)

        await app(scope, receive, check)

    TestClient(spy).post("/settings/taxes/accounts", data=ACCOUNTS, follow_redirects=False)
    assert stored == [3]


def test_a_refused_form_comes_back_as_typed_with_an_error_snackbar(client: TestClient) -> None:
    page = client.post("/settings/taxes/rates", data={"rate": "abc", "deduction": "50"})
    assert page.status_code == 400
    assert 'value="abc"' in page.text
    assert 'data-flash-level="error"' in page.text
    profile = client.post("/jpk", data={"first_name": "Janina"})
    assert 'value="Janina"' in profile.text


def test_an_incomplete_save_is_a_warning(client: TestClient) -> None:
    response = client.post(
        "/settings/taxes/accounts", data={"zus": "PL00 1111"}, follow_redirects=False
    )
    assert response.headers["location"].endswith("flash=accounts_partial")
    page = client.get(response.headers["location"]).text
    assert 'data-flash-level="warning"' in page
    assert 'value="PL00 1111"' in page

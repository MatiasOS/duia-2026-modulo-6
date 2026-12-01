"""Check garment-only shopping and selection in a live full-catalog Streamlit app.

Run: python tests/e2e/browser_garment_options.py http://localhost:8501
The test creates two chats and reads their persisted turns through the API.
"""
import argparse
import re

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ui", nargs="?", default="http://localhost:8501")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--chrome", action="store_true", help="use installed Google Chrome")
    args = parser.parse_args()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome" if args.chrome else None)
        page = browser.new_page()
        page.goto(args.ui)
        chat = page.get_by_test_id("stChatInputTextArea")

        def send(message, count):
            chat.fill(message)
            chat.press("Enter")
            expect(page.locator('[class*="st-key-assistant-turn-"]')).to_have_count(count, timeout=180000)
            session = re.search(r"[?&]chat=([^&]+)", page.url)[1]
            response = page.request.get(f"{args.api}/sessions/{session}")
            assert response.ok
            return response.json()["turns"][-1]

        trousers = send("Casamiento de noche en enero. Busco solo pantalón talle 44, hasta $180.000.", 1)
        assert trousers["turn"]["decision"] == "recommend"
        assert all(len(combo) == 1 and combo[0]["id"].startswith("PAN-")
                   for combo in trousers["details"]["options"])

        page.get_by_role("button", name=re.compile("Nueva conversación")).click()
        outfit = send(
            "Casamiento de noche en enero. Busco saco talle 50, camisa M, pantalón talle 44 y zapatos 42. Hasta $1.500.000.",
            1,
        )
        jacket = next(product["id"] for product in outfit["turn"]["recommendation"]["products"]
                      if product["id"].startswith("SAC-"))
        page.get_by_role("button", name="Mantener esta prenda").click()
        expect(page.get_by_text(f"Mantengo tu selección: {jacket}.")).to_be_visible(timeout=180000)
        for count, (message, prefix) in enumerate(
            (("Mostrame opciones de camisa", "CAM-"), ("Otro pantalón", "PAN-"), ("Otros zapatos", "ZAP-")),
            start=3,
        ):
            turn = send(message, count)
            choices = turn["details"]["options"]
            assert len(choices) == 3
            assert all(jacket in {product["id"] for product in combo} for combo in choices)
            assert len({product["id"] for combo in choices for product in combo
                        if product["id"].startswith(prefix)}) == 3
        browser.close()


if __name__ == "__main__":
    main()

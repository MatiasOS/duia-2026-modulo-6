"""Browser end-to-end check (Playwright): chat and admin against a running `python run.py`.

    pip install playwright && python -m playwright install chromium
    python tests/e2e/browser_check.py /tmp/shots docs/img/logo-unicen.png

It runs three phases in one browser. Chat: the success case, another option, a bare "m" answering
the shirt-size question, a size without stock, and resuming the first conversation from the sidebar
list. Admin: temperature 0.0 -> 0.4 with the keyboard in the settings, an image upload for SAC-0388
and a CSV import of a new product, SAC-0999. Chat again: a recommendation shows the uploaded image,
and another one picks the imported product.

It CHANGES the data through the admin (uploads an image, imports SAC-0999, sets temperature 0.4).
Restore afterwards: git checkout data/ && rm -rf storage/admin_settings.json storage/images storage/backups
&& python run.py --rebuild. Not part of the unittest suites (its name does not start with test_).
"""
import json
import sys
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

UI = "http://localhost:8501"
API = "http://localhost:8000"
OUT = Path(sys.argv[1])
IMAGE = sys.argv[2]
OUT.mkdir(parents=True, exist_ok=True)
results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(("PASS " if ok else "FAIL ") + name + (f" · {detail}" if detail else ""), flush=True)


def health():
    return json.load(urllib.request.urlopen(API + "/health"))


REPLY = '[class*="st-key-assistant-turn-"]'
"""An assistant turn: a keyed container in the chat history, not a chat message (it has no avatar)."""


def replies(page):
    return page.locator(REPLY)


def wait_turns(page, n, timeout=180_000):
    page.wait_for_function(f"document.querySelectorAll('{REPLY}').length >= {n}", timeout=timeout)
    idle(page)


def idle(page, timeout=180_000):
    """Wait until Streamlit finished rerunning (no 'running' status widget)."""
    page.wait_for_timeout(600)
    page.wait_for_function(
        "!document.querySelector('[data-testid=\"stStatusWidget\"]') || "
        "!document.querySelector('[data-testid=\"stStatusWidget\"]').innerText.includes('Running')",
        timeout=timeout)
    page.wait_for_timeout(800)


def send(page, text, expect_turns):
    box = page.locator('[data-testid="stChatInputTextArea"]')
    box.fill(text)
    box.press("Enter")
    wait_turns(page, expect_turns)


def last_reply(page):
    return replies(page).last.inner_text()


def shot(page, name):
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=True)


with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1400, "height": 1000})

    page.goto(UI)
    page.get_by_role("heading", name="Asistente de vestuario").first.wait_for(timeout=120_000)
    idle(page)
    shot(page, "01-chat-inicio")
    check("chat carga con título y bienvenida", page.get_by_text("Contame para qué evento es").count() > 0)

    page.get_by_role("button", name="Caso exitoso: casamiento de noche en verano").click()
    wait_turns(page, 3)
    shot(page, "02-chat-caso-exitoso")
    reply = last_reply(page)
    check("caso exitoso recomienda SAC-0388 + CAM-1102", "SAC-0388" in reply and "CAM-1102" in reply, reply[:120])
    check("separa prendas propias", "Lo que ya tenés" in reply)

    send(page, "Mostrame otra opción", 4)
    reply = last_reply(page)
    check("otra opción cambia el saco", "Te muestro otra opción" in reply and "SAC-0451" in reply, reply[:120])
    shot(page, "03-chat-otra-opcion")

    page.get_by_role("button", name="Nueva conversación").click()
    idle(page)
    send(page, "Casamiento de noche en enero, saco talle 50 y camisa, hasta $300.000", 1)
    reply = last_reply(page)
    check("pide talle de camisa", "talle de camisa" in reply, reply[:120])
    send(page, "m", 2)
    reply = last_reply(page)
    check("entiende 'm' como talle de camisa", "talle M" in reply and "Recomendación" in reply, reply[:120])
    shot(page, "04-chat-talle-m")

    send(page, "y si es talle 54?", 3)
    reply = last_reply(page)
    check("talle sin stock ofrece talles disponibles", "sí hay" in reply, reply[:160])
    shot(page, "05-chat-talle-sin-stock")

    sidebar = page.locator('[data-testid="stSidebar"]')
    sidebar.get_by_role("button", name="Tengo un casamiento a la noche en enero").first.click()
    wait_turns(page, 4)
    check("retoma conversación anterior con un clic", replies(page).count() == 4, f"{replies(page).count()} turnos")
    shot(page, "06-chat-retomar")

    page.goto(UI + "/admin")
    page.get_by_role("heading", name="Administración").first.wait_for(timeout=120_000)
    idle(page)
    shot(page, "07-admin-catalogo")
    check("admin carga catálogo", page.locator('[data-testid="stDataFrame"], [data-testid="stDataFrameResizable"]').count() > 0)

    page.get_by_role("tab", name="Configuración").click()
    page.wait_for_timeout(500)
    slider = page.locator('[data-testid="stSlider"]').filter(has_text="Temperatura").get_by_role("slider")
    slider.focus()
    for _ in range(8):
        slider.press("ArrowRight")
    page.locator('[data-testid="stForm"]').first.get_by_role("button", name="Guardar").click()
    idle(page)
    page.get_by_text("Configuración guardada y aplicada").wait_for(timeout=60_000)
    temp = health()["temperature"]
    check("temperatura guardada desde el admin", abs(temp - 0.4) < 1e-6, f"health temperature={temp}")
    shot(page, "08-admin-config")

    page.get_by_role("tab", name="Imágenes").click()
    page.wait_for_timeout(500)
    panel = page.locator('[role="tabpanel"]:visible')
    panel.locator('[data-testid="stSelectbox"]').first.click()
    page.get_by_role("option", name="SAC-0388 · Saco tropical azul marino").click()
    idle(page)
    page.get_by_role("tab", name="Imágenes").click()
    page.wait_for_timeout(500)
    panel = page.locator('[role="tabpanel"]:visible')
    panel.locator('input[type="file"]').set_input_files(IMAGE)
    idle(page)
    panel.get_by_role("button", name="Subir imagen").click()
    idle(page)
    page.get_by_text("Imagen subida").wait_for(timeout=120_000)
    check("imagen subida", True)
    page.get_by_role("tab", name="Imágenes").click()
    page.wait_for_timeout(800)
    preview = page.evaluate("Array.from(document.querySelectorAll('img')).some(i => i.src.includes('/images/SAC-0388') && i.naturalWidth > 0)")
    check("la vista previa del admin muestra la imagen subida", preview)
    shot(page, "09-admin-imagen")

    page.get_by_role("tab", name="Importar / exportar").click()
    page.wait_for_timeout(800)
    csv_path = OUT / "nuevo.csv"
    csv_path.write_text("id,type,name,color,color_name,price,stock,season,description,image,occasions\n"
                        "SAC-0999,jacket,Saco lino terracota,#B5552B,terracota,185000,50:2;52:1,summer,"
                        "\"Saco de lino terracota, liviano y formal para casamiento de noche en verano.\",,"
                        "night_wedding;formal\n",
                        encoding="utf-8")
    page.locator('[role="tabpanel"]:visible input[type="file"]').set_input_files(str(csv_path))
    idle(page)
    page.get_by_role("tab", name="Importar / exportar").click()
    page.wait_for_timeout(800)
    page.get_by_role("button", name="Importar", exact=True).click()
    idle(page)
    page.get_by_text("Importación aplicada").wait_for(timeout=120_000)
    check("importación CSV aplicada", True)
    shot(page, "10-admin-import")

    page.goto(UI)
    page.get_by_role("heading", name="Asistente de vestuario").first.wait_for(timeout=120_000)
    idle(page)
    page.get_by_role("button", name="Nueva conversación").click()
    idle(page)
    send(page, "Casamiento de noche en enero, saco talle 50 azul, hasta $250.000", 1)
    imgs = page.locator(f'{REPLY} img[src*="/images/SAC-0388"]')
    loaded = imgs.count() and page.evaluate(
        f"Array.from(document.querySelectorAll('{REPLY} img')).some(i => i.src.includes('/images/SAC-0388') && i.naturalWidth > 0)")
    check("el chat muestra la imagen del producto recomendado", loaded, last_reply(page)[:100])
    shot(page, "11-chat-con-imagen")

    send(page, "mejor en terracota", 2)
    reply = last_reply(page)
    check("recomienda el producto importado (color nuevo)", "SAC-0999" in reply, reply[:120])
    shot(page, "12-chat-producto-importado")

    browser.close()

passed = sum(ok for _, ok, _ in results)
print(f"\n{passed}/{len(results)} checks passed")
(OUT / "results.json").write_text(json.dumps(results, ensure_ascii=False, indent=2))

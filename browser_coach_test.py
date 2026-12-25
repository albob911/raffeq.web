"""Full student flow on loopback with a temporary database and fake providers."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server

from app import create
from research_ai import SECTIONS
from store import connect, initialize

with TemporaryDirectory() as folder, sync_playwright() as p:
    path = Path(folder) / "students.db"
    initialize(path, True)
    with closing(connect(path)) as db, db:
        db.execute("""INSERT INTO web_orders(student, product, amount, topic, method, reference, digest, status, created)
                      VALUES(1,'research',30,'كيف نقارن متوسطين؟','vodafone','EXAMPLE','test','approved',1)""")
    report = {k:"ملاحظات للتحقق من التحليل ومن الأدلة" for k in SECTIONS}
    with patch("app.settings",return_value=("fake",{2},4)), patch("app.send_code",return_value=True) as sms, patch("research_ai.generate",return_value=report) as ai:
        server = make_server("127.0.0.1",0,lambda *_: None)
        server.app = create(path=path,local_bot=True,demo_port=server.server_port)
        Thread(target=server.serve_forever,daemon=True).start()
        browser=p.chromium.launch(channel="chrome")
        page=browser.new_page(viewport={"width":390,"height":860})
        page.set_default_timeout(5000)
        page.goto(f"http://127.0.0.1:{server.server_port}/")
        page.fill("#accountId","1")
        page.click("#identify button")
        page.wait_for_selector("#verify")
        page.fill("#otp",sms.call_args.args[2])
        page.click("#verify .primary")
        page.locator("#recent").get_by_text("✦ مساعد البحث").click()
        page.fill("#coach [name=subject]","الرياضيات")
        page.fill("#coach [name=part]","حساب المتوسطين")
        page.fill("#coach [name=notes]","ملاحظات الطالب من ورقة العمل حول الفرق بين المتوسطين")
        page.check("#coach [name=consent]")
        page.click("#coachForm button")
        page.wait_for_selector("#saveCoach")
        ai.assert_called_once()
        assert page.locator("#feedback article").count()==6
        assert page.evaluate("document.querySelector('#coach').scrollWidth<=document.querySelector('#coach').clientWidth")
        with page.expect_download() as download:
            page.click("#saveCoach")
        text = download.value.path().read_text(encoding="utf-8-sig")
        assert "حساب المتوسطين" in text and report["analysis"] in text
        page.click("#editCoach")
        assert page.input_value("#coach [name=part]")=="حساب المتوسطين"
        browser.close()
        server.shutdown()
        print("Paid student coach, feedback, draft and download passed")

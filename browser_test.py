from threading import Thread
from tempfile import TemporaryDirectory
from pathlib import Path
from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server
from app import create, ROOT
from test_app import image_bytes, pdf_bytes
from store import connect
from contextlib import closing

with TemporaryDirectory() as folder, sync_playwright() as p:
    server=make_server("127.0.0.1",0,create(path=Path(folder)/"test.db"))
    with closing(connect(Path(folder)/"test.db")) as db, db:
        db.execute("UPDATE students SET points=8 WHERE id=4")
    Thread(target=server.serve_forever,daemon=True).start()
    browser=p.chromium.launch(channel="chrome")
    page=browser.new_page(viewport={"width":1366,"height":900})
    page.set_default_timeout(4500)
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    page.route("http://127.0.0.1:8080/**",lambda route: route.fulfill(
        response=route.fetch(url=route.request.url.replace(":8080",":"+str(server.server_port)),
                             headers={**route.request.headers,"Host":"127.0.0.1:8080"})))
    page.goto("http://127.0.0.1:8080")
    def sign_in(uid):
        if page.locator("header .logout").is_visible():
            page.click("header .logout")
        page.fill("#accountId",uid)
        page.click("#identify button")
        page.wait_for_selector("#verify")
        page.fill("#otp",page.inner_text("#sampleCode"))
        page.click("#verify .primary")
    page.wait_for_selector("#identify")
    page.evaluate("document.fonts.ready")
    page.wait_for_timeout(350)
    page.screenshot(path=ROOT/"instance"/"login.png")
    sign_in("٥")
    page.wait_for_selector("#choose")
    page.set_viewport_size({"width":390,"height":860})
    page.click(".stage:first-of-type")
    page.screenshot(path=ROOT/"instance"/"grade.png")
    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
    page.click("#choose .primary")
    page.wait_for_selector("#main")
    sign_in("1")
    page.wait_for_selector("#main")
    for width in (1366,390):
        page.set_viewport_size({"width":width,"height":900})
        page.screenshot(path=ROOT/"instance"/f"preview-{width}.png")
        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
    page.click(".hero .primary")
    page.fill("textarea","موضوع بحث تجريبي")
    page.click("#topicForm button")
    page.click("[data-channel=instapay]")
    assert page.inner_text("#destination")=="DEMO-ONLY"
    page.wait_for_timeout(350)
    page.screenshot(path=ROOT/"instance"/"payment.png")
    assert page.evaluate("document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth")
    page.click("#nextPayment")
    page.click("#backPayment")
    page.click("[data-channel=vodafone]")
    page.click("#nextPayment")
    page.fill("[name=reference]","TEST0001")
    page.set_input_files("[name=receipt]",{"name":"img.png","mimeType":"image/png","buffer":image_bytes()})
    page.click("#proof .primary")
    page.wait_for_selector("#all strong")
    assert not page.get_by_text("✦ مساعد البحث",exact=True).count()
    sign_in("2")
    page.once("dialog",lambda dialog:dialog.accept())
    page.click("#queue .primary")
    assert not page.get_by_text("✦ مساعد البحث",exact=True).count()
    page.set_input_files("[name=pdf]",{"name":"test.pdf","mimeType":"application/pdf","buffer":pdf_bytes()})
    page.click("#queue form button")
    page.wait_for_selector("#queue>p")
    sign_in("1")
    page.wait_for_selector("#main")
    page.locator("#recent").get_by_text("✦ مساعد البحث").click()
    assert page.input_value("#coachForm [name=question]")=="موضوع بحث تجريبي"
    assert page.is_disabled("#coachForm button[type=submit]")
    page.click("#closeCoach")
    with page.expect_download() as download:
        page.click("#recent a")
    assert download.value.path().read_bytes().startswith(b"%PDF")
    sign_in("4")
    page.wait_for_selector("#owner")
    assert page.text_content("#points")=="4"
    assert "4 نقطة" in page.locator("#users .entry").filter(has_text="#4").inner_text()
    for width in (390,1366):
        page.set_viewport_size({"width":width,"height":900})
        page.wait_for_timeout(250)
        page.screenshot(path=ROOT/"instance"/f"owner-{width}.png")
        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
    page.click("#people summary")
    page.fill("#newUser input","76767")
    page.on("dialog",lambda dialog:dialog.accept())
    page.click("#newUser button")
    card=page.locator("#users .entry").filter(has_text="#76767")
    card.get_by_text("تعيين أدمن").click()
    card.get_by_text("سحب صلاحية الأدمن").wait_for()
    card.get_by_text("حظر",exact=True).click()
    card.get_by_text("فك الحظر").click()
    card.get_by_text("تعيين أدمن").wait_for()
    page.click("[data-tab=finance]")
    page.locator("#channels button").first.click()
    page.locator("#channels button").first.get_by_text("تشغيل").wait_for()
    page.click("[data-tab=log]")
    page.wait_for_selector("#audit strong")
    assert not errors,errors
    print("Browser checkout, review, delivery, download and owner controls passed")
    browser.close()
    server.shutdown()

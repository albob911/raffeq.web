import hashlib
import hmac
import io
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode

from PIL import Image
from pypdf import PdfWriter
from werkzeug.exceptions import Unauthorized

from app import create
from security import telegram
from store import connect

BASE = "http://127.0.0.1:8080"
HEADERS = {"Origin":BASE, "X-Nazrtak":"1"}


def image_bytes(color="red"):
    stream=io.BytesIO()
    Image.new("RGB",(100,100),color).save(stream,"PNG")
    return stream.getvalue()


def pdf_bytes():
    stream=io.BytesIO()
    writer=PdfWriter()
    writer.add_blank_page(width=72,height=72)
    writer.write(stream)
    return stream.getvalue()


class TestApp(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name)/"test.sqlite3"
        self.client=create(path=self.path).test_client()
        self.db=connect(self.path)
        self.addCleanup(self.db.close)
        self.switch(1)

    def get(self,path="me"):
        return self.client.get("/api/"+path,base_url=BASE)

    def post(self,path,data=None):
        return self.client.post("/api/"+path,base_url=BASE,data=data,headers=HEADERS)

    def switch(self,uid):
        code = self.post("code",{"uid":uid}).json["demo_code"]
        self.assertEqual(self.post("login",{"code":code}).status_code,200)

    def test_half_points(self):
        self.db.execute("UPDATE students SET points=8 WHERE id=1")
        self.db.commit()
        self.assertEqual(self.get().json["student"]["points"],4)
        self.switch(4)
        self.assertEqual(self.get("owner?q=1").json["users"][0]["points"],4)
        for bad in ("-1","4.25","4.1","1e3","", "4."):
            self.assertEqual(self.post("owner/users/1",{"action":"points","value":bad}).status_code,400)
        for value, units in [("4.5",9),("0",0),("4",8)]:
            self.assertEqual(self.post("owner/users/1",{"action":"points","value":value}).status_code,200)
            self.assertEqual(self.db.execute("SELECT points FROM students WHERE id=1").fetchone()[0], units)
            self.assertEqual(self.get("owner?q=1").json["users"][0]["points"],float(value))

    def test_snapshot(self):
        from import_snapshot import provision
        target=self.path.with_name("copy.sqlite3")
        self.db.execute("CREATE TABLE bot_storage(key,value)")
        self.db.execute("INSERT INTO bot_storage VALUES ('instance','0123456789ab')")
        self.db.execute("ALTER TABLE payments ADD COLUMN id INTEGER")
        self.db.execute("UPDATE students SET points=8 WHERE id=1")
        self.db.commit()
        with self.assertRaises(ValueError):
            provision(self.path,"000000000000",target)
        self.assertEqual(provision(self.path,"0123456789ab",target),4)
        with self.assertRaises(FileExistsError):
            provision(self.path,"0123456789ab",target)
        copied=connect(target,"ro")
        self.addCleanup(copied.close)
        self.assertEqual(copied.execute("SELECT points FROM students WHERE id=1").fetchone()[0],8)

    def test_login_and_grade(self):
        self.post("logout")
        self.assertEqual(self.get().status_code,401)
        self.assertEqual(self.post("login",{"as":4}).status_code,401)
        self.assertEqual(self.post("code",{"uid":-1}).status_code,400)
        code=self.post("code",{"uid":5}).json["demo_code"]
        self.assertEqual(self.post("login",{"code":"wrong"}).status_code,401)
        self.assertEqual(self.post("login",{"code":code}).status_code,200)
        self.assertEqual(self.post("login",{"code":code}).status_code,401)
        self.assertIsNone(self.get().json["student"]["grade"])
        self.assertEqual(self.post("grade",{"grade":"g2"}).status_code,200)
        self.assertEqual(self.post("grade",{"grade":"g3"}).status_code,400)
        self.switch(5)
        self.assertEqual(self.get().json["student"]["grade"],"g2")

    def buy(self,key="research",color="red",ref="ABCDE"):
        return self.post("orders",dict(product=key,method="vodafone",topic="Test topic",
                        reference=ref,amount=1,receipt=(io.BytesIO(image_bytes(color)),"test.png")))

    def test_research(self):
        self.assertEqual(self.buy().status_code,201)
        self.assertEqual(self.get().json["orders"][0]["amount"],30)
        self.assertEqual(self.buy(ref="ABCDF").status_code,409)
        self.assertEqual(self.buy(color="blue").status_code,409)
        self.assertEqual(self.post("orders/1/approved").status_code,403)
        self.assertEqual(self.get("files/1/receipt").status_code,403)
        self.switch(2)
        def upload(data):
            return self.post("orders/1/deliver",dict(pdf=(io.BytesIO(data),"test.pdf"))).status_code
        self.assertEqual(upload(pdf_bytes()),409)
        self.assertEqual(self.get("files/1/receipt").status_code,200)
        self.assertEqual(self.post("orders/1/approved").status_code,200)
        self.assertEqual(self.post("orders/1/approved").status_code,409)
        self.assertEqual(upload(b"bad"),400)
        pdf=pdf_bytes()
        self.assertEqual(upload(pdf),200)
        self.switch(3)
        self.assertEqual(self.get("files/1/pdf").status_code,404)
        self.assertEqual(self.buy().status_code,400)
        self.switch(1)
        self.assertEqual(self.get("files/1/pdf").data,pdf)
        self.assertEqual(self.get().json["student"]["plan"],"free")

    def test_plan(self):
        self.assertEqual(self.buy("pro").status_code,201)
        self.switch(2)
        self.assertEqual(self.post("orders/1/approved").status_code,200)
        self.switch(1)
        student=self.get().json["student"]
        self.assertEqual(student["plan"],"pro")
        self.assertEqual(self.buy("pro","blue","ABCDE2").status_code,201)
        self.switch(2)
        self.post("orders/2/approved")
        self.switch(1)
        self.assertEqual(self.get().json["student"]["expiry"]-student["expiry"],30*86400)

    def test_guard(self):
        self.assertEqual(self.client.post("/api/login",base_url=BASE).status_code,403)
        self.switch(2)
        self.buy()
        self.assertEqual(self.post("orders/1/approved").status_code,409)
        self.db.execute("UPDATE students SET banned=1 WHERE id=2")
        self.db.commit()
        self.assertEqual(self.get().status_code,403)

    def test_owner_only(self):
        self.assertNotIn("books",self.get().json)
        for uid in (1,2,3):
            self.switch(uid)
            self.assertEqual(self.get("owner").status_code,403)
            self.assertEqual(self.post("owner/users/1",{"action":"ban"}).status_code,403)
            self.assertEqual(self.post("owner/methods/vodafone",{"action":"pause"}).status_code,403)
        self.switch(4)
        self.assertTrue(self.get().json["owner"])
        self.assertEqual(self.post("owner/users/4",{"action":"ban"}).status_code,403)
        def manage(action,value=""):
            return self.post("owner/users/987",{"action":action,"value":value}).status_code
        for key,value in [("add","g2"),("plan","pro"),("points","100"),("grade","g3"),("promote","")]:
            self.assertEqual(manage(key,value),200)
        user=self.get("owner?q=987").json["users"][0]
        self.assertEqual((user["grade"],user["points"],user["plan"],user["admin"]),("g3",100,"pro",True))
        self.assertEqual(manage("ban"),200)
        self.assertEqual(manage("promote"),409)
        self.assertEqual(manage("unban"),200)
        self.assertNotIn(987,self.get("owner").json["admins"])
        self.assertEqual(len(self.get("owner").json["audit"]),7)

    def test_access_changes(self):
        self.switch(4)
        self.post("owner/users/2",{"action":"demote"})
        self.post("owner/methods/vodafone",{"action":"pause"})
        self.switch(2)
        self.assertFalse(self.get().json["admin"])
        self.assertEqual(self.post("orders/1/approved").status_code,403)
        self.switch(1)
        self.assertEqual(self.buy().status_code,409)
        self.switch(4)
        self.post("owner/methods/vodafone",{"action":"resume"})
        self.post("owner/users/2",{"action":"promote"})
        self.switch(1)
        self.assertEqual(self.buy().status_code,201)
        self.switch(2)
        self.assertEqual(self.post("orders/1/approved").status_code,200)
        self.switch(4)
        data=self.get("owner").json
        self.assertEqual(data["methods"][0]["revenue"],30)
        self.assertEqual(data["audit"][0]["action"],"approved")

    def test_live_code_mock(self):
        from unittest.mock import patch
        from login_codes import Challenges
        from werkzeug.exceptions import TooManyRequests
        base="https://nazrtak.test"
        headers={"Origin":base,"X-Nazrtak":"1"}
        with patch("app.settings",return_value=("fake",{2},4)), patch("app.send_code",return_value=True) as send:
            live=create(base,self.path).test_client()
            def post(path,data):
                return live.post("/api/"+path,base_url=base,headers=headers,data=data)
            self.assertEqual(post("login",{"as":4}).status_code,401)
            self.assertEqual(post("code",{"uid":4}).json,{"ok":True})
            code=send.call_args.args[2]
            self.assertEqual(post("code",{"uid":4}).status_code,429)
            self.assertEqual(post("login",{"code":code}).status_code,200)
            self.assertTrue(live.get("/api/me",base_url=base).json["owner"])
        codes=Challenges()
        key,code=codes.issue(11)
        with self.assertRaises(TooManyRequests):
            codes.issue(11)
        for _ in range(5):
            with self.assertRaises(Unauthorized):
                codes.verify(key,"bad")
        with self.assertRaises(Unauthorized):
            codes.verify(key,code)
        key,code=codes.issue(12)
        with patch("login_codes.time.monotonic",return_value=float("inf")):
            with self.assertRaises(Unauthorized):
                codes.verify(key,code)

    def test_local_bot(self):
        import json
        from unittest.mock import patch
        from urllib.error import HTTPError
        with patch("app.settings",return_value=("fake",{2},4)), patch("login_codes.urlopen") as telegram_api:
            local=create(path=self.path,local_bot=True).test_client()
            def post(path,data):
                return local.post("/api/"+path,base_url=BASE,headers=HEADERS,data=data)
            self.assertNotIn(b"sampleCode",local.get("/",base_url=BASE).data)
            self.assertEqual(post("login",{"as":"4"}).status_code,401)
            telegram_api.side_effect=HTTPError("mock",401,"unauthorized",{},None)
            self.assertEqual(post("code",{"uid":2}).status_code,503)
            telegram_api.side_effect=None
            telegram_api.return_value.__enter__.return_value.read.return_value=b'{"ok":true}'
            response=post("code",{"uid":4})
            self.assertEqual(response.json,{"ok":True})
            payload=json.loads(telegram_api.call_args.args[0].data)
            self.assertEqual(payload["chat_id"],4)
            code=payload["text"].split("<code>")[1].split("</code>")[0]
            self.assertEqual(len(code),6)
            self.assertEqual(post("login",{"code":code}).status_code,200)
            self.assertTrue(local.get("/api/me",base_url=BASE).json["owner"])

    def test_research_access(self):
        from unittest.mock import patch
        from research_ai import FIELDS
        url = "research/1/coach"
        fields = dict(subject="رياضيات", question="كيف نقارن المتوسطات؟", part="المقارنة",
                      notes="هذه ملاحظات تجريبية للمقارنة بين المجموعتين", consent="yes",
                      reference="must not be sent", student="1")
        self.assertEqual(self.buy().status_code,201)
        self.client.application.config["DEMO_MODE"]=False
        with patch("research_ai.generate",return_value={"analysis":"sample"}) as generate:
            self.assertEqual(self.post(url,fields).status_code,403)
            self.switch(2)
            self.assertEqual(self.post("orders/1/approved").status_code,200)
            for uid in (2,4,5):
                self.switch(uid)
                if uid==5:
                    self.post("grade",{"grade":"g2"})
                self.assertEqual(self.post(url,fields).status_code,403)
            self.switch(1)
            self.assertEqual(self.post(url,dict(fields,consent="no")).status_code,400)
            generate.assert_not_called()
            self.assertEqual(self.post(url,fields).status_code,200)
            self.assertEqual(set(generate.call_args.args[0]),set(FIELDS))
            self.assertEqual(self.post(url,fields).status_code,429)

    def test_research_states(self):
        from unittest.mock import patch
        url="research/1/coach"
        self.buy()
        self.client.application.config["DEMO_MODE"]=False
        fields=dict(subject="جغرافيا",question="ما أسباب الظاهرة؟",part="ملاحظات",
                    notes="أمثلة متنوعة جُمعت من مصادر مختلفة للمقارنة",consent="yes")
        with patch("research_ai.generate",return_value={}) as generate:
            for item,status,expected in [("research","rejected",403),("standard","approved",403),("research","ready",200)]:
                with self.db:
                    self.db.execute("UPDATE web_orders SET product=?,status=?",(item,status))
                self.assertEqual(self.post(url,fields).status_code,expected)
            generate.assert_called_once()

    def test_research_review(self):
        import research_ai
        from unittest.mock import patch
        fields=research_ai.parse_fields(dict(subject="تاريخ",question="ما أثر التغيرات؟",part="المقارنة",
                                  notes="هذه ملاحظات من الكتاب لاختبار المراجعة",sources="كتاب المدرسة"))
        result={k:"ملاحظات للمراجعة [1]" for k in research_ai.SECTIONS}
        with patch("research_ai.groq_key",return_value="test"), patch("research_ai.completion",side_effect=[result,result]) as provider:
            self.assertEqual(research_ai.generate(fields),result)
            self.assertEqual(provider.call_count,2)
        for bad in ("http://fake.example","مصدر وهمي رقم [2]",""):
            with self.assertRaises(ValueError):
                research_ai.validate_result(dict(result,evidence=bad),1)

    def test_signature(self):
        fields={"user":'{"id":987}',"auth_date":"100"}
        key=hmac.new(b"WebAppData",b"token",hashlib.sha256).digest()
        fields["hash"]=hmac.new(key,b'auth_date=100\nuser={"id":987}',hashlib.sha256).hexdigest()
        raw=urlencode(fields)
        self.assertEqual(telegram(raw,"token",110)[0],987)
        for value,now in [(raw,401),(raw+"0",110),(raw+"&user=x",110)]:
            with self.assertRaises(Unauthorized):
                telegram(value,"token",now)


if __name__=="__main__":
    unittest.main()

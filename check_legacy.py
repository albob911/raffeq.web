"""Read-only compatibility check using a temporary SQLite backup."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
import ast
from store import BOT, LEGACY, METHODS, PRODUCTS, connect, exists, initialize, verify


def snapshot(db):
    tables = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'web_%'")
    return {name:list(db.execute('SELECT * FROM "' + name.replace('"','""') + '" ORDER BY rowid'))
            for name, in tables}


if __name__ == "__main__":
    source = ast.parse((BOT/"studybot.py").read_text(encoding="utf-8-sig"))
    constants = {node.targets[0].id:ast.literal_eval(node.value) for node in source.body
                 if isinstance(node,ast.Assign) and isinstance(node.targets[0],ast.Name)
                 and node.targets[0].id in ("PAYMENT_METHODS","PRICES")}
    assert constants["PAYMENT_METHODS"] == METHODS
    assert constants["PRICES"] == {k:v[1] for k,v in PRODUCTS.items() if k!="research"}
    with TemporaryDirectory() as temp:
        path = Path(temp)/"test.sqlite3"
        with closing(connect(LEGACY,"ro")) as original, closing(connect(path,"rwc")) as copy:
            original.backup(copy)
            verify(copy)
            old = snapshot(copy)
            first_setup = not exists(copy, "web_orders")
        initialize(path,False,Path(temp))
        initialize(path,False,Path(temp))
        backup = Path(temp)/"before-web.sqlite3"
        assert backup.exists() == first_setup
        for file in ([path, backup] if first_setup else [path]):
            with closing(connect(file,"ro")) as db:
                verify(db)
                assert snapshot(db) == old
    print("Payment destinations, prices, schema, backup and legacy records checked.")

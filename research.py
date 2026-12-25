from http.client import HTTPException
from threading import BoundedSemaphore

from flask import Blueprint, abort, current_app, g, jsonify, request

import research_ai

research = Blueprint("research", __name__)
capacity = BoundedSemaphore(2)


def eligible_order(oid):
    if not 0 < oid < 2**63 or g.admin or g.student["grade"] != "g2":
        abort(403)
    row = g.db.execute("""SELECT topic FROM web_orders WHERE id=? AND student=?
                        AND product='research' AND status IN ('approved','ready')""",
                       (oid,g.uid)).fetchone()
    if not row:
        abort(403)
    return row


@research.post("/api/research/<int:oid>/coach")
def coach(oid):
    eligible_order(oid)
    if current_app.config["DEMO_MODE"]:
        return jsonify(error="المعاينة لا تتصل بمزوّد الذكاء الاصطناعي. استخدم حسابك الحقيقي بعد تأكيد الدفع."),403
    if request.form.get("consent") != "yes":
        return jsonify(error="راجع الموافقة على إرسال نص البحث أولًا."),400
    try:
        fields = research_ai.parse_fields(request.form)
    except ValueError as error:
        return jsonify(error=str(error)),400
    if not capacity.acquire(blocking=False):
        return jsonify(error="المساعد مشغول حاليًا. جرّب بعد دقيقة."),429
    try:
        report = research_ai.generate(fields)
    except (OSError, HTTPException, ValueError, KeyError, TypeError, IndexError, RuntimeError, RecursionError) as exc:
        current_app.logger.warning("Research feedback unavailable (%s)",type(exc).__name__)
        return jsonify(error="تعذّر إتمام المراجعة. احتفظ بملاحظاتك وجرّب تاني بعد شوية."),503
    finally:
        capacity.release()
    return jsonify(report=report)

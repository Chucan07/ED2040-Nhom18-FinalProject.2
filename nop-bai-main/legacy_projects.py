

def open_project(db, app, project_id):
    # Tìm đúng dự án theo project_id
    proj = next((p for p in db["projects"] if p["id"] == project_id), None)

    if proj is None:
        return logout(app)
    else:
        # Làm mới hoàn toàn dữ liệu cũ trước khi nạp dự án mới
        app["current_project_id"] = proj["id"]
        app["tasks_view"] = []
        app["form_inputs"] = {"task_name": "", "member_name": "", "new_title": "", "new_pin": ""}

        # Nạp đúng tên, mã PIN và công việc của riêng dự án này (vd: Dự án 2 -> PIN 2)
        app["current_title"] = proj["title"]
        app["current_pin"] = proj["pin"]
        app["tasks_view"] = list(proj["tasks"])
        return proj


def create_project(db, app, title, pin):
    title = title.strip()
    pin = pin.strip()

    if not title or not pin:
        return {"ok": False, "message": "Vui lòng nhập tên dự án mới và mã PIN riêng."}
    else:
        new_proj = {
            "id": f"proj_{len(db['projects']) + 1}",
            "title": title,
            "pin": pin,
            "owner_email": app["email"],
            "tasks": []
        }
        db["projects"].append(new_proj)
        open_project(db, app, new_proj["id"])
        return {"ok": True, "project": new_proj}


def delete_project(db, app, confirmed):
    proj_id = app.get("current_project_id")
    proj = next((p for p in db["projects"] if p["id"] == proj_id), None)

    if proj is None or not confirmed:
        return {"ok": False, "message": "Chưa xác nhận hoặc không tìm thấy dự án."}
    else:
        db["projects"] = [p for p in db["projects"] if p["id"] != proj_id]
        remaining = [p for p in db["projects"] if p["owner_email"] == app["email"]]

        if len(remaining) > 0:
            open_project(db, app, remaining[0]["id"])
        else:
            logout(app)

        return {"ok": True, "deleted_id": proj_id}


def logout(app):
    app["current_project_id"] = None
    app["current_title"] = ""
    app["current_pin"] = ""
    app["tasks_view"] = []
    return None

__all__ = [
    'create_project',
    'delete_project',
    'logout',
    'open_project',
]

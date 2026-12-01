from app.core.workspace import Principal


def test_personal_can_manage_and_filters_by_user_without_org():
    who = Principal("u")

    assert who.can_manage
    assert who.project_filter() == {"user_id": "u", "org_id": None}


def test_only_admin_manages_in_an_organization():
    assert Principal("u", "org_1", "admin").can_manage
    assert not Principal("u", "org_1", "member").can_manage
    assert not Principal("u", "org_1", "basic_member").can_manage
    assert not Principal("u", "org_1", None).can_manage
    assert Principal("u", "org_1", "admin").project_filter() == {"org_id": "org_1"}

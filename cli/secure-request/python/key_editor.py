"""Edit one OS-vault entry without issuing a token or transmitting a request."""

from auth import Manager, account_status
from limits import Limits
from protocol import Failure
from vault import Vault

LABELS = {"010": "국내·해외주식", "210": "국내파생", "220": "해외파생"}
STATES = {
    "valid": "유효",
    "missing": "미발급",
    "expired": "만료",
    "renew_due": "갱신 예정",
    "clock_changed": "시계 확인",
}


def read_private(ui, title, prompt, value, limit):
    # @rule 보관함에 쓸 값은 화면이나 설정 객체에 복사하지 않는다. 입력 중에도 길이를 표시하지 않는다.
    invalid = False
    previous = ""
    while True:
        state = "입력 오류" if invalid else "입력 중" if value else "입력 대기"
        if state != previous:
            ui.draw(
                title,
                "보관함 등록",
                [(prompt, state)],
                0,
                "입력한 문자는 보이지 않습니다. 공백 없는 영문, 숫자, 기호만 쓸 수 있습니다.",
                "Enter 다음  Backspace 삭제  Esc 취소",
            )
            previous = state
        key = ui.key()
        if key == "esc":
            return False
        if key == "resize":
            previous = ""
        elif key == "back":
            if value:
                value.pop()
        elif key == "enter":
            if invalid:
                raise Failure("invalid_credentials")
            if value:
                return True
        elif (
            not invalid
            and len(key) == 1
            and 33 <= ord(key) <= 126
            and len(value) < limit
        ):
            value.append(ord(key))
        else:
            invalid = True


def edit_key(ui, profile, code):
    # @source https://developers.hanaw.com/guides/apply
    # @rule 상품과 프로필을 확인한 뒤 운영체제 보관함에만 저장한다. 기존 값은 표시하지 않는다.
    key, secret = bytearray(), bytearray()
    try:
        manager = Manager(profile, Vault(), Limits(), None, product=code)
        status = account_status(manager)
        exists = status["configured"]
        title = LABELS[code] + "  " + code + "  ·  " + profile
        action = "교체" if exists else "등록"
        state = STATES.get(status.get("token"), "미발급")
        expires = (status.get("expires_at") or "")[:19].replace("T", " ")
        rows = [("앱 키", "등록됨" if exists else "미등록"), ("토큰", state)]
        if expires:
            rows.append(("만료 시각 (KST)", expires))
        while True:
            ui.draw(
                title,
                "운영체제 보관함",
                rows,
                0,
                "여기서는 토큰을 발급하지 않습니다. 앱 키는 일반 설정과 따로 저장합니다.",
                "Enter 앱 키 " + action + "  Esc 돌아가기",
            )
            pressed = ui.key()
            if pressed == "resize":
                continue
            if pressed != "enter":
                return ""
            break
        if not read_private(ui, title, "App Key", key, 512) or not read_private(
            ui, title, "App Secret", secret, 1024
        ):
            return "앱 키 입력을 취소했습니다."
        note = (
            "기존 앱 키를 교체하면 이전 키의 토큰을 삭제합니다."
            if exists
            else "선택한 상품의 앱 키를 보관함에 등록합니다."
        )
        while True:
            if ui.columns() < len(profile) + 10:
                ui.draw(
                    title,
                    "프로필 전체를 확인하세요.",
                    [("상품", code)],
                    0,
                    "창을 넓혀야 앱 키를 저장할 수 있습니다.",
                    "Esc 취소",
                )
                if ui.key() == "esc":
                    return "앱 키 입력을 취소했습니다."
                continue
            ui.draw(
                title,
                "앱 키 " + action + " 확인",
                [("프로필", profile), ("상품", code)],
                1,
                note,
                "Y 지금 " + action + "  Esc 취소",
            )
            pressed = ui.key().lower()
            if pressed == "resize":
                continue
            if pressed != "y":
                return "앱 키 입력을 취소했습니다."
            break
        manager.configure(key.decode("ascii"), secret.decode("ascii"), replace=exists)
        return code + " 앱 키를 보관함에 저장했습니다."
    except Failure as exc:
        return {
            "profile_exists": "이미 등록된 상품입니다. 상태를 다시 확인하세요.",
            "duplicate_app_key": "같은 앱 키가 다른 상품에 등록돼 있습니다.",
            "invalid_credentials": "앱 키 또는 시크릿 형식을 확인하세요.",
        }.get(
            exc.code,
            "보관함을 확인할 수 없습니다. 운영체제의 자격 증명 관리자를 확인하세요.",
        )
    finally:
        for field in (key, secret):
            field[:] = b"\0" * len(field)

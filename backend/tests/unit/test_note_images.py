"""插图的两个关键点：能力串签名与「什么算图片」。

能力串是笔记插图唯一的读权限来源——图片是 `<img src>` 拉取的，带不了 Bearer 头。
所以这里必须锁住三件事：确定性（URL 存进正文后不能失效）、绑定关系（换 id 或换用户
就验不过）、范围隔离（笔记的串不能拿去开别的资源）。
"""

from app.api.notes import _image_path
from app.config import settings
from app.infra.security import sign_capability, verify_capability
from app.repo.notes import IMAGE_MIME, MAX_IMAGE_BYTES

SECRET = "test-secret"
IMG = "11111111-1111-1111-1111-111111111111"
USER = "22222222-2222-2222-2222-222222222222"


def test_signature_is_deterministic():
    # 带时效的签名不行：URL 会被写进正文长期保存，过期就全变裂图
    a = sign_capability("noteimg", f"{IMG}:{USER}", SECRET)
    b = sign_capability("noteimg", f"{IMG}:{USER}", SECRET)
    assert a == b
    assert len(a) == 32


def test_verify_accepts_own_signature():
    sig = sign_capability("noteimg", f"{IMG}:{USER}", SECRET)
    assert verify_capability("noteimg", f"{IMG}:{USER}", sig, SECRET)


def test_verify_rejects_other_image():
    sig = sign_capability("noteimg", f"{IMG}:{USER}", SECRET)
    other = "33333333-3333-3333-3333-333333333333"
    assert not verify_capability("noteimg", f"{other}:{USER}", sig, SECRET)


def test_verify_rejects_paired_user_swap():
    # 只换 user 也必须验不过，否则等于「拿到一张图的 URL 就能看别人的」
    sig = sign_capability("noteimg", f"{IMG}:{USER}", SECRET)
    assert not verify_capability(
        "noteimg", f"{IMG}:{'44444444-4444-4444-4444-444444444444'}", sig, SECRET
    )


def test_verify_rejects_other_scope():
    sig = sign_capability("noteimg", f"{IMG}:{USER}", SECRET)
    assert not verify_capability("filedownload", f"{IMG}:{USER}", sig, SECRET)


def test_verify_rejects_empty_and_other_secret():
    assert not verify_capability("noteimg", f"{IMG}:{USER}", "", SECRET)
    sig = sign_capability("noteimg", f"{IMG}:{USER}", "another-secret")
    assert not verify_capability("noteimg", f"{IMG}:{USER}", sig, SECRET)


def test_image_path_carries_id_user_and_sig():
    path = _image_path(IMG, USER)
    assert path.startswith(f"/notes/images/{IMG}?u={USER}&k=")
    sig = path.split("k=", 1)[1]
    assert len(sig) == 32
    # 生产签名用的是 settings.jwt_secret，这里按真实密钥验一次，锁住「拼出来的路径能自证」
    assert verify_capability("noteimg", f"{IMG}:{USER}", sig, settings.jwt_secret)


def test_svg_is_not_an_image_type():
    # SVG 能内嵌脚本，插图只收位图
    assert ".svg" not in IMAGE_MIME
    assert set(IMAGE_MIME) == {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def test_image_size_cap_is_8mb():
    assert MAX_IMAGE_BYTES == 8 * 1024 * 1024

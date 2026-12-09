import hashlib

import pytest

from z8cfg import yamlio
from z8cfg.model import BuildError, Z8File

from conftest import all_sample_bins


@pytest.mark.parametrize("path", all_sample_bins())
def test_dump_build_is_byte_exact(path):
    z = Z8File.load(path)
    text = yamlio.dumps(z.to_dict())
    rebuilt = Z8File.from_dict(yamlio.loads(text))
    assert bytes(rebuilt.data) == bytes(z.data)
    assert hashlib.sha256(bytes(rebuilt.data)).hexdigest() == z.sha256()
    assert rebuilt.crc_ok


def test_dump_has_expected_structure(user_bin):
    d = Z8File.load(user_bin).to_dict()
    assert d["format"] == "z8cfg/1"
    assert d["source"]["firmware"] == "03.10"
    assert set(d["photo_banks"]) == set("ABCD") == set(d["custom_banks"])
    pb = d["photo_banks"]["A"]
    assert pb["fields"]["nef_compression"] == "High Efficiency*"
    assert pb["fields"]["iso_auto_min_shutter"] == "1/4000 s"
    assert pb["picture_controls"]["table_1"][0]["name"] == "AUTO"
    assert pb["picture_controls"]["table_2"][2]["name"] == "NEUTRAL"
    cb = d["custom_banks"]["C"]
    assert cb["fields"]["self_timer_delay"] == "2 s"
    assert cb["fields"]["imenu_photo"][0] == "Set Picture Control"
    assert len(d["descriptors"]) == 5 and all(len(x) == 11 for x in d["descriptors"])


def test_edited_yaml_builds_with_new_value(user_bin):
    z = Z8File.load(user_bin)
    d = z.to_dict()
    d["custom_banks"]["C"]["fields"]["self_timer_delay"] = "5 s"
    z2 = Z8File.from_dict(d)
    assert z2.get("custom", "C", "self_timer_delay") == "5 s"
    assert z2.crc_ok and z2.crc_stored != z.crc_stored
    # only the one slot (plus CRC) changed
    diff = [i for i in range(len(z.data)) if z.data[i] != z2.data[i]]
    assert diff[:1] == [z.block_base("custom", "C") + 268]
    assert all(i >= len(z.data) - 2 for i in diff[1:])


def test_build_refuses_wrong_layout(user_bin):
    d = Z8File.load(user_bin).to_dict()
    d["header"]["layout"]["photo_bank_size"] = 19996
    with pytest.raises(BuildError):
        Z8File.from_dict(d)
    d = Z8File.load(user_bin).to_dict()
    d["source"]["file_size"] = 340350
    with pytest.raises(BuildError):
        Z8File.from_dict(d)


def test_build_refuses_unknown_format(user_bin):
    d = Z8File.load(user_bin).to_dict()
    d["format"] = "z8cfg/99"
    with pytest.raises(BuildError):
        Z8File.from_dict(d)

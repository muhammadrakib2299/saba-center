"""The pure layer: phones, sidecars, credentials.

These are the functions that decide where an account is routed and whether its files can
be trusted. They have no I/O, so they can be tested exhaustively.
"""

from __future__ import annotations

import json

import pytest

from app.server.domain import phones
from app.server.domain.credential import SessionError, read_credential
from app.server.domain.sidecar import SidecarError, parse_sidecar
from app.server.domain.states import CountrySource
from tests.conftest import make_session_file, make_sidecar


class TestPhones:
    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("+90 537 619 5445", "905376195445"),
            ("905376195445.session", "905376195445"),
            ("  34643850914 ", "34643850914"),
            ("", ""),
        ],
    )
    def test_normalise(self, raw: str, expected: str) -> None:
        assert phones.normalise_phone(raw) == expected

    @pytest.mark.parametrize(
        "phone,iso",
        [
            ("2385912118", "cv"),  # Cape Verde
            ("34643850914", "es"),  # Spain
            ("963992400915", "sy"),  # Syria
            ("4915224256996", "de"),  # Germany
            ("447415175318", "gb"),  # United Kingdom
        ],
    )
    def test_country_from_number(self, phone: str, iso: str) -> None:
        """The number is the source of truth, not the sidecar (B4)."""
        resolved = phones.resolve_country(phone, sidecar_country="117")
        assert resolved.iso == iso
        assert resolved.source is CountrySource.E164

    @pytest.mark.parametrize(
        "iso,name",
        [
            ("sz", "Eswatini"),  # not Swaziland, renamed 2018
            ("mk", "North Macedonia"),  # not Macedonia, 2019
            ("tr", "Türkiye"),  # not Turkey, 2022
            ("cz", "Czechia"),
            ("cv", "Cabo Verde"),
        ],
    )
    def test_a_renamed_country_is_named_as_it_is_now(self, iso: str, name: str) -> None:
        """`phonenumbers` ships a CLDR snapshot that predates these five.

        The browser's own `Intl.DisplayNames` does not, and the price matrix uses it because a
        price row carries only an ISO code — so Inventory and Sales named a country one thing
        while Prices and the Dashboard named it another, about the same rows (§131). An
        operator holding Eswatini stock had to know the two words meant one country.
        """
        assert phones.country_name(iso) == name

    def test_a_country_that_was_never_renamed_is_left_to_the_library(self) -> None:
        """The override is a patch over five stale entries, not a copy of CLDR."""
        assert phones.country_name("es") == "Spain"
        assert phones.country_name("br") == "Brazil"
        assert phones.country_name("zz") is None

    def test_nanp_area_code_resolves(self) -> None:
        """R4: the predecessor refused to guess +1 and left those numbers untargetable."""
        assert phones.resolve_country("12125550123").iso == "us"

    def test_numeric_sidecar_country_is_never_trusted(self) -> None:
        """F3: sidecars carry 107, 117, 70, 78 as 'countries'."""
        resolved = phones.resolve_country("999999999999", sidecar_country="117")
        assert resolved.iso is None
        assert resolved.source is CountrySource.AMBIGUOUS

    def test_valid_iso_sidecar_is_a_fallback(self) -> None:
        resolved = phones.resolve_country("999999999999", sidecar_country="TH")
        assert (resolved.iso, resolved.source) == ("th", CountrySource.SIDECAR)

    def test_mask_keeps_the_ends(self) -> None:
        assert phones.mask("905376195445") == "90537…445"
        assert phones.mask("12345") == "12345"


class TestSidecar:
    def test_proxy_is_a_six_element_array(self, tmp_path) -> None:
        """C4: the audit documents an object; every real sidecar carries an array."""
        path = make_sidecar(tmp_path / "1.json", "2385912118")
        sidecar = parse_sidecar(json.loads(path.read_text(encoding="utf-8")))

        assert sidecar.proxy is not None
        assert sidecar.proxy.kind == "socks5"  # PySocks type 2
        assert (sidecar.proxy.host, sidecar.proxy.port) == ("203.0.113.10", 1000)
        assert sidecar.proxy.password == "proxy-password-secret"

    def test_proxy_object_form_is_accepted_too(self) -> None:
        sidecar = parse_sidecar(
            {
                "phone": "905376195445",
                "proxy": {"type": "http", "addr": "example.test", "port": 8080},
            }
        )
        assert sidecar.proxy is not None
        assert (sidecar.proxy.kind, sidecar.proxy.port) == ("http", 8080)

    def test_missing_proxy_is_fine(self) -> None:
        assert parse_sidecar({"phone": "905376195445", "proxy": None}).proxy is None

    def test_broken_proxy_is_an_error_not_a_guess(self) -> None:
        with pytest.raises(SidecarError):
            parse_sidecar({"phone": "905376195445", "proxy": [2, "host-only"]})

    def test_no_phone_is_an_error(self) -> None:
        with pytest.raises(SidecarError):
            parse_sidecar({"first_name": "nobody"})

    def test_filename_is_evidence_when_the_field_is_missing(self) -> None:
        sidecar = parse_sidecar({"first_name": "x"}, fallback_phone="905376195445")
        assert sidecar.phone == "905376195445"

    def test_fingerprint_is_preserved_whole(self, tmp_path) -> None:
        path = make_sidecar(tmp_path / "1.json", "2385912118")
        sidecar = parse_sidecar(json.loads(path.read_text(encoding="utf-8")))
        assert sidecar.device_fingerprint["device"] == "Motorola Moto G51 5G"
        assert sidecar.device_fingerprint["tz_offset"] == -3600
        assert sidecar.device_fingerprint["lang_pack"] == "android"

    def test_twofa_presence(self) -> None:
        assert parse_sidecar({"phone": "1", "twoFA": ""}).twofa_present is False
        assert parse_sidecar({"phone": "1", "twoFA": "hunter2"}).twofa_present is True


class TestCredential:
    def test_reads_the_auth_key(self, tmp_path) -> None:
        path = make_session_file(tmp_path / "x.session")
        credential = read_credential(path)
        assert credential.dc_id == 4
        assert len(credential.auth_key) == 256  # V2
        assert credential.schema_version == 8

    def test_canonical_form_is_library_neutral(self, tmp_path) -> None:
        path = make_session_file(tmp_path / "x.session")
        canonical = read_credential(path).to_canonical(api_id=6, api_hash="a" * 32)
        assert set(canonical) == {
            "dc_id",
            "server_address",
            "port",
            "auth_key_hex",
            "api_id",
            "api_hash",
            "source_schema_version",
        }
        assert len(canonical["auth_key_hex"]) == 512

    def test_reading_never_modifies_the_file(self, tmp_path) -> None:
        path = make_session_file(tmp_path / "x.session")
        before = path.read_bytes()
        read_credential(path)
        assert path.read_bytes() == before

    def test_a_non_session_file_is_rejected(self, tmp_path) -> None:
        path = tmp_path / "not.session"
        path.write_bytes(b"this is not a database")
        with pytest.raises(SessionError):
            read_credential(path)

    def test_missing_file_is_rejected(self, tmp_path) -> None:
        with pytest.raises(SessionError):
            read_credential(tmp_path / "nope.session")

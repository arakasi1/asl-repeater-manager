"""ISP short names (fork feature): the short name the page shows for a session's ISP, and the site's own in
[sessions] isp_names. The full names below are spelled as DB-IP's ASN Lite file has them, or are made up."""

import tempfile
import unittest
from pathlib import Path

from smelite.config import Settings, load_settings
from smelite.isp_names import parse_aliases, short_name


class ShortNameTests(unittest.TestCase):
    def test_national_providers_get_the_name_people_know(self):
        cases = {
            "Space Exploration Technologies Corporation": "Starlink",
            "SpaceX Services, Inc.": "Starlink",
            "CenturyLink Communications, LLC": "CenturyLink",
            "Qwest Communications Company, LLC": "CenturyLink",
            "Level 3 Parent, LLC": "CenturyLink",
            "Charter Communications Inc": "Spectrum",
            "Comcast Cable Communications, LLC": "Comcast",
            "Cox Communications Inc.": "Cox",
            "Cellco Partnership DBA Verizon Wireless": "Verizon",
            "Verizon Business": "Verizon",
            "T-Mobile USA, Inc.": "T-Mobile",
            "AT&T Services, Inc.": "AT&T",
            "AT&T Mobility LLC": "AT&T",
            "AT&T Enterprises, LLC": "AT&T",
            "Hughes Network Systems, LLC": "HughesNet",
            "Frontier Communications of America, Inc.": "Frontier",
            "Google Fiber Inc.": "Google Fiber",
            "Amazon.com, Inc.": "AWS",
            "DIGITALOCEAN-ASN": "DigitalOcean",
            "DigitalOcean, LLC": "DigitalOcean",
        }
        for org, short in cases.items():
            self.assertEqual(short_name(org), short, org)

    def test_small_spelling_differences_still_match(self):
        # DB-IP spells some providers several ways: punctuation, case and corporate words don't matter.
        for org in ("Charter Communications", "Charter Communications, Inc", "Charter Communications LLC",
                    "  charter   communications,  inc. "):
            self.assertEqual(short_name(org), "Spectrum", org)
        for org in ("ViaSat,Inc.", "ViaSat, Inc.", "Viasat, Inc."):
            self.assertEqual(short_name(org), "Viasat", org)

    def test_lookalikes_keep_their_own_names(self):
        self.assertEqual(short_name("Comcast International Holdings UK Limited"), "Comcast International Holdings UK")
        self.assertEqual(short_name("Cox Enterprises Inc"), "Cox Enterprises")
        self.assertEqual(short_name("T-Mobile Austria GmbH"), "T-Mobile Austria GmbH")

    def test_an_unknown_name_loses_its_trailing_corporate_words(self):
        cases = {
            "Example Rural Telephone Cooperative, Inc.": "Example Rural Telephone Cooperative",
            "Example Valley Communications, LLC": "Example Valley",
            "Example Broadband Holdings Group Ltd": "Example Broadband",
            "Example Telephone Co.": "Example Telephone",
            "Example Fiber L.L.C.": "Example Fiber",
            "Example Wireless Services, LP": "Example Wireless",
            "Example Mountain Networks Corporation": "Example Mountain",
            "Example Net Technologies Limited": "Example Net",
            "EXAMPLE-AS64500": "Example",
            "Example Fiber,Inc.": "Example Fiber",
            "Example Partnership DBA Example Mobile": "Example Mobile",
        }
        for org, short in cases.items():
            self.assertEqual(short_name(org), short, org)

    def test_only_whole_words_are_corporate(self):
        for org in ("Cisco", "Example Telco", "Example Incline Wireless", "Example Coop"):
            self.assertEqual(short_name(org), org)

    def test_a_name_is_never_emptied_or_left_hanging(self):
        self.assertEqual(short_name("Communications Inc"), "Communications")
        self.assertEqual(short_name("Example Lilly and Company"), "Example Lilly and Company")
        self.assertEqual(short_name("Example Bank of the Company"), "Example Bank of the Company")
        # An abbreviation keeps its last period.
        self.assertEqual(short_name("Example Telecom S.A."), "Example Telecom S.A.")

    def test_all_capitals_become_mixed_case_but_initialisms_stay(self):
        cases = {
            "TDS TELECOM": "TDS Telecom",
            "EXAMPLE CABLE ONE, INC.": "Example Cable One",
            "AT&T": "AT&T",
            "WTC T-MOBILE RESELLER": "WTC T-Mobile Reseller",
            "EXAMPLE TELECOM S.A.": "Example Telecom S.A.",
            "KDDI CORPORATION": "KDDI",
            "OVH SAS": "OVH SAS",
            "EXAMPLE CITY NET": "Example City Net",
        }
        for org, short in cases.items():
            self.assertEqual(short_name(org), short, org)
        # A name in mixed case is left as it is.
        self.assertEqual(short_name("ExampleNet RURAL"), "ExampleNet RURAL")

    def test_an_as_number_and_a_blank_pass_through(self):
        self.assertEqual(short_name("AS64500"), "AS64500")
        self.assertEqual(short_name(""), "")
        self.assertEqual(short_name("   "), "")
        self.assertEqual(short_name(None), "")

    def test_the_sites_own_names_come_first(self):
        aliases = {"space exploration technologies corporation": "Sat Internet",
                   "example rural telephone cooperative, inc.": "Example Co-op",
                   "as64500": "Example Ham Net"}
        self.assertEqual(short_name("Space Exploration Technologies Corporation", aliases), "Sat Internet")
        # Matched on the whole name, in any case and spacing.
        self.assertEqual(short_name("EXAMPLE RURAL  Telephone Cooperative, Inc.", aliases), "Example Co-op")
        self.assertEqual(short_name("Example Rural Telephone Cooperative", aliases), "Example Rural Telephone Cooperative")
        self.assertEqual(short_name("AS64500", aliases), "Example Ham Net")
        self.assertEqual(short_name("CenturyLink Communications, LLC", aliases), "CenturyLink")
        self.assertEqual(short_name("", aliases), "")

    def test_the_sites_own_names_match_in_any_case_and_spacing(self):
        aliases = {"Example  Valley Telephone, Inc.": "Valley Tel"}
        self.assertEqual(short_name("example valley telephone, INC.", aliases), "Valley Tel")
        self.assertEqual(short_name("Example Valley Telephone", aliases), "Example Valley Telephone")


class AliasConfigTests(unittest.TestCase):
    def load(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "smelite.ini"
            path.write_text(text, encoding="utf-8")
            return load_settings(path)

    def test_off_by_default(self):
        self.assertEqual(Settings().isp_names, {})
        self.assertEqual(self.load("[sessions]\nenabled = yes\n").isp_names, {})

    def test_one_name_per_indented_line(self):
        settings = self.load(
            "[sessions]\n"
            "isp_names =\n"
            "    Example Rural Telephone Cooperative, Inc. = Example Co-op\n"
            "    ; a comment\n"
            "    Space   Exploration Technologies Corporation=Sat Internet\n"
            "keep_days = 30\n"
        )
        self.assertEqual(settings.isp_names, {
            "example rural telephone cooperative, inc.": "Example Co-op",
            "space exploration technologies corporation": "Sat Internet",
        })
        self.assertEqual(settings.sessions_days, 30)
        self.assertEqual(short_name("Space Exploration Technologies Corporation", settings.isp_names), "Sat Internet")

    def test_a_line_on_the_key_itself_counts(self):
        settings = self.load("[sessions]\nisp_names = Example Valley Telephone = Valley Tel\n")
        self.assertEqual(settings.isp_names, {"example valley telephone": "Valley Tel"})

    def test_bad_lines_are_skipped_with_a_warning(self):
        with self.assertLogs("smelite.isp_names", "WARNING") as logs:
            aliases = parse_aliases("Example Valley Telephone\n= Nameless\nExample Fiber =\nExample Mesa Net = Mesa Net\n")
        self.assertEqual(aliases, {"example mesa net": "Mesa Net"})
        self.assertEqual(len(logs.output), 3)


if __name__ == "__main__":
    unittest.main()

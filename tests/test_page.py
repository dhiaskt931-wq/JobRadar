"""Offline tests for reading a pasted link. Run: python -m unittest"""
import json
import unittest
from unittest.mock import MagicMock, patch

from collectors import manual, page
from config import load_profile, load_watchlist

POSTING = {"@type": "JobPosting", "title": "Werkstudent Python &amp; Data (m/w/d)", "validThrough": "2020-01-01",
           "hiringOrganization": {"name": "Example Labs"}, "employmentType": ["PART_TIME"],
           "jobLocation": [{"address": {"addressLocality": "Hamburg"}}, {"address": {"addressLocality": "Berlin"}}],
           "description": "&lt;p&gt;You use Python.&lt;/p&gt;" + "text " * 80}


def html_page(data):
    return f'<html><script type="application/ld+json">{json.dumps(data)}</script></html>'


def reply(status=200, text="", **headers):
    response = MagicMock(status_code=status, content=text.encode(), is_redirect=status in (301, 302),
                         headers={"content-type": "text/html; charset=utf-8", **headers})
    response.iter_content.return_value = [text.encode()]
    response.__enter__.return_value = response
    return response


class Reading(unittest.TestCase):
    def test_job_posting(self):
        for data in (POSTING, [POSTING], {"@graph": [{"@type": "WebPage"}, POSTING]}):
            found = page.find_posting(html_page(data))
            self.assertEqual((found["title"], found["company"], found["location"], found["working_time"]),
                             ("Werkstudent Python & Data (m/w/d)", "Example Labs", "Berlin", "part-time"))
            self.assertTrue(found["description"].startswith("You use Python."))
            self.assertTrue(found["expired"])

    def test_broken_data_is_ignored(self):
        self.assertIsNone(page.find_posting('<script type="application/ld+json">{broken</script>'))
        self.assertEqual(page.find_posting(html_page({"@type": "JobPosting"}))["company"], "")

    def test_visible_text(self):
        text, title = page.visible_text("<nav>Menu</nav><header><h1>Praktikum <b>Web</b></h1></header>"
                                        "<p>R&amp;D &lt;3</p><script>x()</script>")
        self.assertEqual((text, title), ("R&D <3", "Praktikum Web"))

    def test_form_values(self):
        profile = {**load_profile(), "watchlist": load_watchlist()}
        values = manual.values_from_page("https://example.com/1", page.find_posting(html_page(POSTING)), profile)
        self.assertEqual((values["job_type"], values["location"], values["company"]),
                         ("Werkstudent", "Berlin", "Example Labs"))
        self.assertIn(values["field"], profile["fields"])


class Download(unittest.TestCase):
    def read(self, *replies, url="https://example.com/job", address="93.184.215.14"):
        with patch("requests.Session.get", side_effect=replies) as get, \
                patch("socket.getaddrinfo", return_value=[(0, 0, 0, "", (address, 443))]):
            self.get = get
            return page.read_page(url)

    def test_complete_page(self):
        self.assertTrue(self.read(reply(404), reply(text=html_page(POSTING)))["complete"])

    def test_linkedin_is_never_opened(self):
        for url in ("https://www.linkedin.com/jobs/view/1", "https://lnkd.in/x"):
            with self.assertRaisesRegex(page.PageError, "LinkedIn"):
                self.read(url=url)
            self.get.assert_not_called()

    def test_redirect_to_linkedin(self):
        with self.assertRaisesRegex(page.PageError, "LinkedIn"):
            self.read(reply(404), reply(302, location="https://de.linkedin.com/jobs/view/1"))

    def test_robots_txt_is_respected(self):
        rules = reply(text="User-agent: *\nDisallow: /job", **{"content-type": "text/plain"})
        with self.assertRaisesRegex(page.PageError, "does not allow"):
            self.read(rules)

    def test_refused_empty_and_private_pages(self):
        for replies, message in (([reply(404), reply(403)], "code 403"), ([reply(404), reply(410)], "any more"),
                                 ([reply(404), reply(text="<p>Please log in</p>")], "login")):
            with self.assertRaisesRegex(page.PageError, message):
                self.read(*replies)
        with self.assertRaisesRegex(page.PageError, "public"):
            self.read(address="192.168.0.1")


if __name__ == "__main__":
    unittest.main()

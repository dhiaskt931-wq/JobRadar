"""Offline tests for the form filler. No real form is opened. Run: python -m unittest"""
import tempfile
import unittest
from pathlib import Path

import form_filler
from config import load_applicant, load_profile

APPLICANT = load_applicant(Path(__file__).parent.parent / "applicant.example.yaml")
PROFILE = {**load_profile(), "languages": {"English": "C1", "German": "B2"}}
ANSWERS = form_filler.prepare_answers({"pay": "", "job_type": "Werkstudent"}, APPLICANT, PROFILE, german=True)
FORM = """<form onsubmit="window.sent = true; return false">
<label for=a>Vorname</label><input id=a name=first_name>
<label for=b>E-Mail* (erforderlich)</label><input id=b name=email type=email>
<label for=c>Geburtsdatum* (erforderlich)</label><input id=c name=birthday type=date>
<label for=d>Ich stimme zu*</label><input id=d type=checkbox name=consent>
<label for=e>Deutsche Sprachkenntnisse*</label><select id=e name=x><option>Bitte auswählen<option>B1<option>B2</select>
<label for=f>LinkedIn</label><input id=f name=y>
<input type=file name="documents.cv"><input type=file name="documents.other">
<button type=submit onclick="window.clicked = true">Bewerbung senden</button></form>"""


def field(label, kind="text", name="custom_attribute_1", **more):
    return {"label": label, "kind": kind, "name": name, "id": "", "combobox": False, "options": [], **more}


class Deciding(unittest.TestCase):
    def answer(self, *args, **more):
        return form_filler.answer_for(field(*args, **more), ANSWERS)

    def test_only_real_form_websites(self):
        for url in ("https://firm.jobs.personio.de/job/1", "https://jobs.lever.co/firm/1",
                    "https://job-boards.greenhouse.io/firm/jobs/1"):
            self.assertTrue(form_filler.supported(url), url)
        for url in ("https://evil.com/?gh_jid=1", "http://firm.jobs.personio.de/job/1", "https://jobs.personio.de.evil.com/job/1",
                    "https://evil.com/jobs.lever.co", "https://notgreenhouse.io/1", "", None):
            self.assertFalse(form_filler.supported(url), url)

    def test_form_address(self):
        self.assertEqual(form_filler.form_url("https://firm.jobs.personio.de/job/12?#apply?x=1", True),
                         "https://firm.jobs.personio.de/job/12/apply?language=de")
        self.assertEqual(form_filler.form_url("https://jobs.lever.co/firm/12/apply?x=1", False),
                         "https://jobs.lever.co/firm/12/apply")

    def test_known_questions(self):
        self.assertEqual(self.answer("E-Mail*\n(erforderlich)", "email", "email"), APPLICANT["email"])
        self.assertEqual(self.answer("PLZ und Ort*"), f"{APPLICANT['zip']} {APPLICANT['city']}")
        self.assertEqual(self.answer("Straße und Hausnummer"), APPLICANT["street"])
        self.assertEqual(self.answer("Gewünschte Wochenstunden"), APPLICANT["answers"]["hours"]["de"])
        self.assertEqual(self.answer("Verfügbar ab", "date", "available_from"), str(PROFILE["availability"]["earliest_start"]))

    def test_the_user_decides_the_rest(self):
        for label in ("Geburtsort*", "Nationality", "Do you need a visa?", "LinkedIn Profile", "Field of study",
                      "Gehaltsvorstellung Brutto pro Jahr", "Wie viele Stunden stehst Du im Monat zur Verfügung?",
                      "Name of your school", "Wer hat dich empfohlen?", "Für welchen Standort bewirbst Du Dich?"):
            self.assertEqual(self.answer(label), "", label)
        self.assertEqual(self.answer("Geburtsdatum", "date", "birthday"), "")
        self.assertEqual(self.answer("Ich stimme zu", "checkbox"), "")
        self.assertEqual(self.answer("Geschlecht", "select", options=["Männlich", "Weiblich"]), "")

    def test_language_level(self):
        levels = ["Bitte auswählen", "A1", "B1", "B2", "C1"]
        self.assertEqual(self.answer("Deutsche Sprachkenntnisse", "select", options=levels), "B2")
        self.assertEqual(self.answer("English level", "select", options=levels), "C1")
        self.assertEqual(self.answer("Sprachniveau", "select", options=levels), "")  # which language?
        self.assertEqual(self.answer("French level", "select", options=levels), "")

    def test_files(self):
        def kind(name, has_letter):
            return form_filler.file_for({"name": name, "id": ""}, has_letter)
        self.assertEqual([kind("documents.cv", True), kind("documents.cover-letter", True), kind("documents.other", True),
                          kind("documents.other", False), kind("documents.certificate", False)],
                         ["cv", "letter", "", "letter", ""])


class Filling(unittest.TestCase):
    def test_fills_and_never_sends(self):
        from playwright.sync_api import Error, sync_playwright
        with tempfile.TemporaryDirectory() as folder, sync_playwright() as playwright:
            try:
                browser = playwright.chromium.launch(channel="msedge", headless=True)
            except Error:
                self.skipTest("Microsoft Edge is not installed")
            files = {"cv": Path(folder, "CV.pdf"), "letter": Path(folder, "Letter.pdf")}
            for file in files.values():
                file.write_bytes(b"pdf")
            page = browser.new_page()
            page.set_content(FORM)
            result = form_filler.fill(page, ANSWERS, files)
            page.evaluate(form_filler.NOTE, ["<b>Title</b>", ["<img src=x onerror='window.bad=true'>"]])
            values = page.evaluate("[a.value, b.value, c.value, d.checked, e.value, window.sent, window.clicked, window.bad]")
            names = page.evaluate("[...document.querySelectorAll('[type=file]')].map(e => e.files[0].name)")
            browser.close()
        self.assertEqual(values, [APPLICANT["first_name"], APPLICANT["email"], "", False, "B2", None, None, None])
        self.assertEqual(names, ["CV.pdf", "Letter.pdf"])
        self.assertEqual(result["missing"], ["Geburtsdatum", "Ich stimme zu"])
        self.assertEqual(result["optional"], ["LinkedIn"])

    def test_the_program_cannot_click(self):
        code = Path(form_filler.__file__).read_text(encoding="utf-8")
        for command in (".click(", ".press(", ".submit(", "requestSubmit", ".check(", ".dispatch_event("):
            self.assertNotIn(command, code)


if __name__ == "__main__":
    unittest.main()

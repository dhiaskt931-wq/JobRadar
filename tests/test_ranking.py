"""Offline tests for the ranking. Run: python -m unittest"""
import copy
import unittest

from config import load_profile
from ranking import facts
from ranking.ranker import rank_job, rank_jobs

PROFILE = load_profile()
STRONG = "We work with Python, SQL and Git."


def job(**changes):
    base = dict(title="Werkstudent Softwareentwicklung", company="Firm", location="Berlin",
                work_mode="on-site", job_type="Werkstudent", field="software development",
                description=STRONG, working_time="part-time", pay="", start_date="", duration="",
                posted_at="", sports=0)
    return {**base, **changes}


def stars(**changes):
    return rank_job(job(**changes), PROFILE)["stars"]


class Stars(unittest.TestCase):
    def test_skill_match_sets_the_base(self):
        self.assertEqual(stars(), 4)
        self.assertEqual(stars(description="Some Git"), 3)
        self.assertEqual(stars(description="Nothing I know"), 2)

    def test_one_weakness_costs_the_fourth_star(self):
        self.assertEqual(stars(location="Hamburg", work_mode="remote"), 3)
        self.assertEqual(stars(description=STRONG + " Ab dem 4. Semester."), 3)
        self.assertEqual(stars(description=STRONG + " Max. 10 Stunden pro Woche."), 3)

    def test_german_limits(self):
        self.assertEqual(stars(description=STRONG + " Sehr gute Deutschkenntnisse."), 4)
        self.assertEqual(stars(description=STRONG + " Fluent in German."), 3)
        self.assertEqual(stars(description=STRONG + " Verhandlungssichere Deutschkenntnisse."), 2)

    def test_football(self):
        self.assertEqual(stars(sports=1), 5)
        self.assertEqual(stars(sports=1, location="Dortmund"), 5)
        self.assertLessEqual(stars(sports=1, field="loose fit"), 4)
        self.assertLessEqual(stars(sports=1, title="Werkstudent Marketing & Data"), 4)

    def test_low_priority_and_off_topic(self):
        self.assertEqual(stars(title="Werkstudent IT-Support"), 2)
        self.assertEqual(stars(title="Werkstudent HR-Digitalisierung"), 2)

    def test_best_job_comes_first(self):
        shown, _ = rank_jobs([job(description="x"), job(), job(sports=1)], PROFILE)
        self.assertEqual([j["stars"] for j in shown], [5, 4, 2])


class Hidden(unittest.TestCase):
    def test_fake_remote_outside_berlin(self):
        fake = job(location="München", work_mode="remote", description="2 days per week in the office")
        self.assertTrue(rank_job(fake, PROFILE)["hidden"])
        self.assertFalse(rank_job({**fake, "sports": 1}, PROFILE)["hidden"])
        self.assertFalse(rank_job({**fake, "description": "Fully remote"}, PROFILE)["hidden"])

    def test_full_time_setting(self):
        internship = job(job_type="Praktikum", working_time="full-time")
        self.assertTrue(rank_job(dict(internship), PROFILE)["hidden"])
        profile = copy.deepcopy(PROFILE)
        profile["availability"]["full_time_internships"] = True
        self.assertFalse(rank_job(dict(internship), profile)["hidden"])


class Facts(unittest.TestCase):
    def test_german_level(self):
        for text, expected in {
            "Fließende Deutsch- und Englischkenntnisse": "fluent",
            "Fluency in German & English": "fluent",
            "verhandlungssicheres Deutsch": "native",
            "Gute Deutschkenntnisse in Wort und Schrift": "good",
            "Deutsch (mind. C1), Englisch (B1)": "good",
            "English (German is an advantage)": "not needed",
            "German language is NOT necessarily required": "not needed",
            "We use Python": "",
        }.items():
            self.assertEqual(facts.german_level(text), expected, text)

    def test_work_mode(self):
        for claimed, text, expected in [
            ("remote", "a hybrid setup", "hybrid"),
            ("remote", "zwei Tage, also 2 Tage pro Woche im Büro", "hybrid"),
            ("remote", "from anywhere", "remote"),
            ("on-site", "zu 100 % im Homeoffice möglich", "remote"),
            ("remote", "fully remote company, but this is a 100% on-site position", "on-site"),
        ]:
            self.assertEqual(facts.real_work_mode(claimed, text), expected, text)

    def test_hours(self):
        self.assertEqual(facts.hours_per_week("15–20 Stunden pro Woche"), (15, 20))
        self.assertEqual(facts.hours_per_week("16 bis maximal 20 Wochenstunden"), (16, 20))
        self.assertEqual(facts.hours_per_week("(max 20 hours / week)"), (0, 20))
        self.assertEqual(facts.hours_per_week("10-16 Std./Woche"), (10, 16))
        self.assertIsNone(facts.hours_per_week("flexible hours"))

    def test_pay(self):
        self.assertEqual(facts.pay("", "Werkstudent", "16 Euro / Stunde"), ("paid", "16 €/hour"))
        self.assertEqual(facts.pay("", "Werkstudent", "Bruttostundenlohn zwischen 18 EUR und 20 EUR"),
                         ("paid", "18-20 €/hour"))
        self.assertEqual(facts.pay("", "Praktikum", "This internship is unpaid")[0], "unpaid")
        self.assertEqual(facts.pay("", "Praktikum", "We like football")[0], "unknown")
        self.assertEqual(facts.pay("", "Praktikum", "50€ tax free card per month"), ("unknown", ""))

    def test_dates(self):
        self.assertEqual(facts.start_date("", "suchen wir zum 01.02.2099"), "01.02.2099")
        self.assertEqual(facts.start_date("", "ab 01.10.2020"), "now")
        self.assertEqual(facts.start_date("", "Start: Ab sofort"), "now")
        self.assertEqual(facts.duration("", "Duration: 3–6 months"), "3-6 months")
        self.assertEqual(facts.duration("24 months", "für mindestens 12 Monate"), "min. 12 months")
        self.assertEqual(facts.duration("24 months", "nothing here"), "24 months")

    def test_only_mandatory(self):
        self.assertTrue(facts.only_mandatory("Praktikum", "", "ausschließlich als Pflichtpraktikum möglich"))
        self.assertTrue(facts.only_mandatory("Pflichtpraktikum", "Pflichtpraktikant", ""))
        self.assertFalse(facts.only_mandatory("Praktikum", "", "Pflichtpraktikum oder freiwilliges Praktikum"))


if __name__ == "__main__":
    unittest.main()

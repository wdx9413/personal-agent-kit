import unittest

from plan import next_tasks


class PlanTest(unittest.TestCase):
    def test_independent_work(self):
        plan = {"read": [], "draw": [], "publish": ["read", "draw"]}
        self.assertEqual(next_tasks(plan, [], []), ["read", "draw"])
        self.assertEqual(next_tasks(plan, ["read"], []), ["draw"])
        self.assertEqual(next_tasks(plan, ["read", "draw"], ["publish"]), [])
        self.assertEqual(next_tasks(plan, ["read", "draw"], []), ["publish"])
        self.assertEqual(next_tasks(plan, list(plan), []), [])

    def test_invalid_inputs(self):
        for args in [
            ([], [], []),
            ({"": []}, [], []),
            ({"a": ["b"]}, [], []),
            ({"a": ["a"]}, [], []),
            ({"a": ["b"], "b": ["a"]}, [], []),
            ({"a": []}, ["z"], []),
            ({"a": []}, ["a"], ["a"]),
            ({"a": [], "b": ["a"]}, ["b"], []),
            ({"a": []}, "a", []),
            ({"a": []}, [], ["a", "a"]),
            ({"a": []}, [], [1]),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                next_tasks(*args)

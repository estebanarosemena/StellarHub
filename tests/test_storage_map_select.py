"""4.1.1 (#47): on the Storage Checker map a right-click selects the tile under the pointer, a folder too (a left click
opens a folder), and the selected tile holds the side panel, so its buttons (Show in File Explorer...) can be reached
without the tiles crossed on the way taking its place."""
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def js():
    with open(os.path.join(ROOT, "stellarhub", "ui", "js", "modules", "storage.js"), encoding="utf-8") as fh:
        return fh.read()


class MapSelect(unittest.TestCase):
    def test_a_right_click_selects_and_a_second_one_lets_go(self):
        s = js()
        i = s.index("TM.cv.addEventListener('contextmenu'")
        body = s[i:i + 400]
        self.assertIn("e.preventDefault()", body)
        self.assertIn("TM.sel = n && n !== TM.sel ? n : null", body)
        self.assertIn("!TM.hover.free", body)       # the free-space tile is never selected

    def test_the_selected_tile_holds_the_panel(self):
        self.assertIn("let n = TM.sel || TM.hover || TM.cur;", js())

    def test_the_selection_shows_under_the_pointer_too(self):
        self.assertIn("if (TM.sel) { const r = TM.rects.get(TM.sel.id);", js())

    def test_the_hint_says_so(self):
        self.assertIn("T('Click a folder to open it, right-click to select it. Scroll back to go up.')", js())


if __name__ == "__main__":
    unittest.main()

"""Tests that need no model: transliteration, segmentation, rulebook data."""
import unittest

from app import cedict, phonetics, rulebook as rb
from app.room import exemplar_segments


class Offline(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.c = cedict.shared()

    def test_pinyin(self):
        self.assertEqual(phonetics.pinyin_marks("ni3 hao3 lu:4 le5"), "nǐ hǎo lǜ le")
        self.assertEqual(phonetics.pinyin_marks("dou1 gui4 shui3"), "dōu guì shuǐ")

    def test_bopomofo(self):
        self.assertEqual(phonetics.bopomofo("ni3 hao3"), "ㄋㄧˇ ㄏㄠˇ")
        self.assertEqual(phonetics.bopomofo("zhi1 xue2 le5 qu4"), "ㄓ ㄒㄩㄝˊ ˙ㄌㄜ ㄑㄩˋ")
        self.assertEqual(phonetics.bopomofo("yong4 wo3 yuan2"), "ㄩㄥˋ ㄨㄛˇ ㄩㄢˊ")

    def seg(self, s):
        return [x.text for x in self.c.segment(s) if not x.is_punct]

    def test_particles_stay_separate(self):
        self.assertEqual(self.seg("我吃了饭了。"), ["我", "吃", "了", "饭", "了"])
        self.assertEqual(self.seg("他跑得很快。"), ["他", "跑", "得", "很", "快"])
        self.assertEqual(self.seg("這是我昨天買的書。"), ["這", "是", "我", "昨天", "買", "的", "書"])

    def test_grammar_shapes_not_names(self):
        # 中都 is also the city Zhongdu; here it is 在…中 + 都 'all'
        self.assertEqual(self.seg("联邦机构中都享有同等地位。"), ["联邦", "机构", "中", "都", "享有", "同等", "地位"])
        self.assertEqual(self.seg("我住在台北。"), ["我", "住", "在", "台北"])
        self.assertEqual(self.seg("中国和上海"), ["中国", "和", "上海"])

    def test_frequencies_decide(self):
        self.assertEqual(self.seg("加拿大人权利"), ["加拿大", "人", "权利"])
        self.assertEqual(self.seg("我学过两年中文。"), ["我", "学", "过", "两", "年", "中文"])

    def test_verb_copying(self):
        self.assertEqual(self.seg("她唱歌唱得非常好听。"), ["她", "唱歌", "唱", "得", "非常", "好听"])
        self.assertEqual(self.seg("他说话说得很快。"), ["他", "说话", "说", "得", "很", "快"])

    def test_sentences(self):
        from app.cedict import split_sentences
        def sents(t):
            return [t[a:b] for a, b in split_sentences(t)]
        # a line ending in a comma runs on; a semicolon joins clauses
        self.assertEqual(sents("狗的佛性，\n把正法的命令全部亮了出来。"), ["狗的佛性，\n把正法的命令全部亮了出来。"])
        self.assertEqual(sents("关口；要得到妙悟。"), ["关口；要得到妙悟。"])
        self.assertEqual(sents("一、赵州狗子\n有个僧人问。"), ["一、赵州狗子", "有个僧人问。"])
        self.assertEqual(sents('他问："狗也有佛性吗？"赵州说："无。"'), ['他问："狗也有佛性吗？"', '赵州说："无。"'])

    def test_title_joins_name(self):
        self.assertEqual(self.seg("有个僧人问赵州和尚："), ["有", "个", "僧人", "问", "赵州", "和尚"])
        self.assertEqual(self.seg("趙州和尚，因僧問"), ["趙州", "和尚", "因", "僧", "問"])
        self.assertEqual(self.seg("虚云大师活了很久。"), ["虚云", "大师", "活", "了", "很", "久"])
        # not names: a verb before a surname, a pronoun, a plain noun
        self.assertEqual(self.seg("我们去见李先生吧。"), ["我们", "去", "见", "李", "先生", "吧"])
        self.assertEqual(self.seg("我问他老师在哪。"), ["我", "问", "他", "老师", "在", "哪"])
        self.assertEqual(self.seg("他是和尚。"), ["他", "是", "和尚"])

    def test_mixed_script_word(self):
        self.assertEqual(self.seg("國会以及"), ["國会", "以及"])

    def test_cards(self):
        self.assertEqual({c.label for c in rb.cards_for("了")}, {"modal.change", "aspect.perfective"})
        self.assertEqual(len(rb.cards_for("的")), 3)
        for c in rb.CARDS:
            self.assertIn(c.category, rb.CATEGORIES)

    def test_lexicon_labels(self):
        for w, lab in rb.load_lexicon():
            self.assertIn(rb.category_of(lab), rb.CATEGORIES, w)

    def test_exemplars_parse(self):
        for text, marks in rb.load_exemplars():
            segs = exemplar_segments(self.c, text, marks)
            spans = {(s.start, s.end) for s in segs}
            for a, b, lab in marks:
                self.assertIn((a, b), spans, f"{text} {lab}")
                self.assertIn(rb.category_of(lab), rb.CATEGORIES, lab)
                self.assertEqual(text[segs[[(s.start, s.end) for s in segs].index((a, b))].start:b],
                                 text[a:b])


class ClaudeStream(unittest.TestCase):
    def test_stream_and_json(self):
        import json
        from app.claude_writer import StreamParser, extract_json
        sp = StreamParser()
        lines = [{"type": "system", "subtype": "init", "model": "claude-x"},
                 {"type": "stream_event", "event": {"type": "message_start"}},
                 {"type": "stream_event", "event": {"type": "content_block_delta",
                  "delta": {"type": "text_delta", "text": '```json\n{"translation": "I ate."'}}},
                 {"type": "result", "subtype": "success", "result": '```json\n{"translation": "I ate.", "rules": []}\n```',
                  "total_cost_usd": 0.01}]
        for o in lines:
            sp.feed(json.dumps(o))
        self.assertTrue(sp.done)
        self.assertEqual(sp.model, "claude-x")
        self.assertEqual(extract_json(sp.text)["translation"], "I ate.")
        cut = extract_json('{"translation": "He came.", "rules": [{"symbols": "了"')
        self.assertEqual(cut["translation"], "He came.")
        self.assertTrue(cut["_cut"])

    def test_signin_error(self):
        from app.claude_writer import needs_signin
        self.assertTrue(needs_signin("Not logged in · Please run /login"))


class Platforms(unittest.TestCase):
    """Windows/macOS code that can be checked here without those systems."""

    def test_mac_free_memory(self):
        from app.engine import _mac_available_mb
        vm = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
              "Pages free:                               65536.\n"
              "Pages active:                            400000.\n"
              "Pages inactive:                          131072.\n"
              "Pages speculative:                        65536.\n"
              "Pages purgeable:                          32768.\n")
        self.assertEqual(_mac_available_mb(vm), (65536 + 131072 + 65536 + 32768) * 16384 // 2**20)

    def test_free_memory_here(self):
        from app.engine import mem_available_mb
        self.assertGreater(mem_available_mb(), 0)

    def test_pid_alive(self):
        import os
        import subprocess
        import sys
        from app.room import pid_alive
        self.assertTrue(pid_alive(os.getpid()))
        p = subprocess.Popen([sys.executable, "-c", "pass"])
        p.wait()
        self.assertFalse(pid_alive(p.pid))

    def test_folders_per_os(self):
        import os
        import subprocess
        import sys
        code = ("import os, sys; sys.platform = sys.argv[1]; os.name = sys.argv[2]; "
                "from app import paths; print(paths.CONFIG_DIR); print(paths.DATA_DIR)")
        here = os.path.dirname(os.path.abspath(__file__))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SEARLE_", "XDG_"))}
        env.update(HOME="/home/u", APPDATA=r"C:\Users\u\AppData\Roaming", LOCALAPPDATA=r"C:\Users\u\AppData\Local")
        def run(plat, name, **extra):
            out = subprocess.run([sys.executable, "-c", code, plat, name], cwd=here, capture_output=True,
                                 text=True, env={**env, **extra}, check=True).stdout.split("\n")
            return out[0], out[1]
        self.assertEqual(run("linux", "posix"), ("/home/u/.config/searle", "/home/u/.local/share/searle"))
        self.assertEqual(run("darwin", "posix"), ("/home/u/Library/Application Support/Searle",) * 2)
        win = run("win32", "nt")
        self.assertTrue(win[0].endswith("Roaming/Searle") or win[0].endswith("Roaming\\Searle"), win)
        self.assertTrue(win[1].endswith("Local/Searle") or win[1].endswith("Local\\Searle"), win)
        self.assertEqual(run("linux", "posix", SEARLE_CONFIG="/x/c", SEARLE_DATA="/x/d"), ("/x/c", "/x/d"))

    def test_launcher_argv(self):
        import sys
        from unittest import mock
        from app import claude_writer as cw
        with mock.patch.object(cw, "launcher", return_value="/b/claude-searle-docker"):
            with mock.patch.object(cw, "WINDOWS", True):
                self.assertEqual(cw.launcher_argv(), [sys.executable, "/b/claude-searle-docker"])
            with mock.patch.object(cw, "MACOS", True):
                self.assertEqual(cw.launcher_argv(), [sys.executable, "/b/claude-searle-docker"])
            with mock.patch.object(cw, "WINDOWS", False), mock.patch.object(cw, "MACOS", False):
                self.assertEqual(cw.launcher_argv(), ["/b/claude-searle-docker"])
        with mock.patch.object(cw, "WINDOWS", True):
            self.assertIn("install.ps1", cw.install_hint())
        with mock.patch.object(cw, "MACOS", True):
            self.assertIn("install-macos.sh", cw.install_hint())

    def test_no_model_text(self):
        from app import engine
        t = engine.no_model_text()
        self.assertIn("https://huggingface.co/CohereLabs/tiny-aya-global-GGUF", t)
        self.assertIn("CC-BY-NC 4.0", t)


if __name__ == "__main__":
    unittest.main()

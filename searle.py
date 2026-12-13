#!/usr/bin/env python3
"""Searle: a Chinese Room translator (hanzi -> English) with evidence.

  searle                     open the window
  searle analyse TEXT        print the room's analysis of TEXT as JSON
      --claude [MODEL]       ... with Claude writing the English (Searle's own
                             claude-searle-docker; MODEL e.g. sonnet)
  searle models              list models and whether they fit in memory now
  searle build [MODEL.gguf]  build (or resume building) the room's maps, then
                             check it on a few sentences
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def cli_models():
    from app import engine
    if not engine.model_files():
        print(engine.no_model_text())
    for path, name, mb in engine.model_files():
        ok, need, have = engine.memory_check(path)
        print(f"{'fits' if ok else 'too big now':12} {name}  file {mb/1024:.1f} GB, needs {need/1024:.1f} GB free, "
              f"{have/1024:.1f} GB available")


def cli_analyse(text, model=None, claude=None):
    from app import cedict, engine
    from app.room import Room
    path = model or engine.default_model()
    if not path:
        sys.exit(engine.no_model_text() if not engine.model_files()
                 else "No model fits in the memory available now.")
    eng = engine.Engine(path)
    room = Room(eng, cedict.shared())
    room.load_or_build(lambda n, t, m: print(f"\r{n}/{t} {m[:60]:60}", end="", file=sys.stderr))
    if claude is not None:
        from app.claude_writer import ClaudeWriter
        room.writer = ClaudeWriter(claude)
    an = room.analyse(text, 0, len(text))
    out = {"scope": an.scope, "model": an.model, "writer": an.writer, "error": an.error,
           "timings": an.timings, "symbols": [
        {"symbol": y.text, "label": y.label, "card": y.card.name if y.card else "",
         "context_vote": [(l, round(v, 3)) for l, v in y.ctx_vote[:3]],
         "position": y.position_note,
         "binds_to": an.symbols[y.binds_to[0]].text if y.binds_to else None}
        for y in an.symbols], "answer": an.answer}
    print(json.dumps(out, ensure_ascii=False, indent=1))


def cli_build(model=None):
    import time
    from app import cedict, engine
    from app.room import Room
    path = model or engine.default_model()
    if not path:
        sys.exit(engine.no_model_text() if not engine.model_files()
                 else "No model fits in the memory available now.")
    t0 = time.time()
    eng = engine.Engine(path)
    print(f"loaded {eng.name} ({eng.layer_name}, {engine.DEFAULT_THREADS} threads)", flush=True)
    room = Room(eng, cedict.shared())
    last = [0.0]

    def prog(n, tot, msg):
        if time.time() - last[0] > 20:
            last[0] = time.time()
            print(f"{time.time() - t0:6.0f}s {n}/{tot} {msg}", flush=True)
    print(room.load_or_build(prog), f"in {time.time() - t0:.0f}s", flush=True)
    print(json.dumps(room.stats, ensure_ascii=False), flush=True)
    text = ("我吃了饭了。你去过北京吗？他把书放在桌子上了。她高兴地唱着歌呢。"
            "這是我昨天買的書。他跑得很快。我们明天去看电影吧！我很好，你呢？")
    for s, e in cedict.split_sentences(text):
        an = room.analyse(text, s, e, llm=False)
        print(an.selection, " ".join(f"{y.text}:{y.label}" for y in an.symbols if y.is_instruction),
              flush=True)


def main():
    args = sys.argv[1:]
    if os.name == "nt":
        # the Windows console's own code page can't print hanzi
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (AttributeError, ValueError):
                pass
    if args[:1] == ["models"]:
        return cli_models()
    if args[:1] == ["build"]:
        return cli_build(args[1] if len(args) > 1 else None)
    if args[:1] == ["analyse"] or args[:1] == ["analyze"]:
        model = None
        if "--model" in args:
            i = args.index("--model")
            model = args[i + 1]
            del args[i:i + 2]
        claude = None
        if "--claude" in args:
            i = args.index("--claude")
            nxt = args[i + 1] if i + 1 < len(args) else ""
            if nxt in ("sonnet", "opus", "haiku") or nxt.startswith("claude-"):
                claude = nxt
                del args[i:i + 2]
            else:
                claude = ""
                del args[i]
        return cli_analyse(" ".join(args[1:]), model, claude)
    from app.gui import main as gui_main
    return gui_main()


if __name__ == "__main__":
    sys.exit(main())

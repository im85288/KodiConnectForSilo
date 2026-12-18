# -*- coding: utf-8 -*-
import sys

from resources.lib.silokodi import context

if __name__ == '__main__':
    # Skyline's keys (Back, Play, Menu, Info on Home and the list pages) call
    # this with every press; context runs them without loading the plugin,
    # whose imports were most of a key's time in a fresh Python (context.KEYS).
    if not context.run_key(context.key_mode(sys.argv), sys.argv[0]):
        from resources.lib.silokodi import plugin
        plugin.run(sys.argv)

#!/usr/bin/python3 -I
import os
from pathlib import Path
import socket
import gi
gi.require_version("Gtk","3.0")
from gi.repository import Gtk

owner="OWNER"
assert os.getuid()!=0 and "TITAN_CANARY" not in os.environ
assert not Path("PRIVATE").exists()
assert not any(Path("/tmp",k).exists() for k in "abcd" if k!=owner)
assert not any(Path("/dev",k).exists() for k in ("dri","input"))
assert set(socket.if_nameindex())=={(1,"lo")}
with socket.socket() as client:
    client.settimeout(1)
    assert client.connect_ex(("127.0.0.1",PORT))!=0
Path("/tmp",owner).write_text(owner)
state=Path(os.environ["TITAN_VOLUME"])/"state"
assert state.read_text()==("" if VERSION==1 else owner)
state.write_text(owner)
working_set=bytearray((64 if owner=="c" else 8)*1024*1024)
window=Gtk.Window()
window.set_default_size(1200,740)
style=Gtk.CssProvider()
window.get_style_context().add_provider(style,Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)


def paint(color):
    style.load_from_data(("window { background-color: "+color+"; background-image: none; }").encode())


def key(widget,event):
    if event.string=="z":
        if not any(Path("/tmp",k).exists() for k in "abcd" if k!=owner):
            paint("lime")


paint("yellow" if VERSION==2 else ("red" if owner=="a" else "blue"))
window.connect("key-press-event",key)
window.show_all()
Gtk.main()

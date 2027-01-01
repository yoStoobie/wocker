import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path("scripts").resolve()))
import preflight

names=["one","two"]
good="test one ... ok\ntest two ... ok\ntest result: ok. 2 passed; 0 failed; 0 ignored; 0 measured; 1 filtered out; finished in 0.00s\n"
assert preflight.complete(names,3,good)
for text in [good.replace("two","one"),good.replace("two","other"),good.replace("two ... ok","two ... ignored"),
             good.replace("1 filtered","0 filtered"),good.replace("test one ... ok",""),good+good,good.replace("0 ignored","1 ignored")]:
    assert not preflight.complete(names,3,text),text
assert preflight.inventory(names,"one: test\ntwo: test\n")
assert not preflight.inventory(names,"one: test\none: test\n")
for case in [[],[0,0],[0,2],[-1],[True],["one"]]:
    assert not preflight.selection(names,case)
assert preflight.selection(names,[0,1])
print("PASS incomplete, ignored, duplicate, unexpected, filtered and invalid selections")

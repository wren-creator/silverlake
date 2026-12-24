# Generation Data Groups

Generation Data Groups, the z/OS catalog feature with relative-generation references
(`BASE(0)` the current one, `BASE(-1)` the one before it, `BASE(+1)` reserving the next), have
**no IBM i equivalent**. Checked before building this: no IBM i mention in Rocket Software's,
Fresche's, ASNA's or Profound Logic's product lines, and the one place IBM itself built GDG
emulation off z/OS (`gdgmgr`, for COBOL for AIX, later ported to COBOL for Linux on x86) never
reached ILE COBOL on IBM i. Real IBM i versions data through journaling, commitment control or
application logic, not a catalog base name.

`src/silverlake/system/gdg.py` is Silverlake's **free preview** of this gap, not a simulation of
anything that exists today. It previews a separately licensed, native product (`gdg-for-i`,
ILE RPG + CL, not bundled here) meant to run on a real IBM i partition. Teach it as that: a
forward-looking bridge, not captured or diffed against PUB400 the way the rest of this project's
docs are.

## Commands

`CRTGDG GDGBASE(name) LIB(lib) LIMIT(1-9999) [SCRATCH(*YES|*NO)] [EMPTY(*YES|*NO)] [TEXT(...)] [AUT(...)]`
creates the base, a `*GDG` object so it gets ordinary object authority, `GRTOBJAUT`, `DSPOBJAUT`
and `WRKOBJ` for free. `ADDGDG GDGBASE(name)` reserves the next generation (`(+1)`) and returns
its real object name; it is not cataloged yet. `CMTGDG GDGBASE(name)` catalogs the reservation as
the new `(0)`, rolling off the oldest generation past `LIMIT`. `ABTGDG GDGBASE(name)` discards the
reservation instead; the absolute generation number it used is never reused. `DLTGDG` refuses
while a reservation is outstanding. `WRKGDG GDGBASE(name)` lists the base's generations, any
pending reservation, and any orphaned ones.

**Why `CMTGDG`/`ABTGDG` are explicit commands**: on z/OS, a GDG's catalog entry updates at job-step
end, not at allocation. Silverlake has no job step that outlives one command the line itself
issues, so the licensed product's own v1 design makes the same simplification: the reservation is
only real once something explicitly commits it.

**`SCRATCH`/`EMPTY`** mirror z/OS's base attributes, applied once a commit pushes the base past
`LIMIT`: `SCRATCH(*YES)` (the default) drops the oldest generation outright; `SCRATCH(*NO)` keeps
it, listed in `WRKGDG` as orphaned instead of deleted. `EMPTY(*YES)` empties the whole group down
to just the generation that was committed, rather than rolling off one at a time; `EMPTY(*NO)`
(the default) rolls off a single generation per commit, same as `SCRATCH` alone would.

## Resolving `(0)`, `(-1)`, `(+1)`

`OVRDBF FILE(name) TOFILE(LIB/BASE(0))` lets an existing RPG or COBOL program that opens a fixed
file name read or write a generation with no code change, the same way a real GDG shop uses
`OVRDBF` today. `cl/parser.py` carries one narrow, documented exception to its "no nested
parentheses" rule for exactly this shape (`(+n)`, `(0)`, `(-n)` immediately after a name); every
other nested parenthesis still raises as before. A negative or `(0)` reference resolves straight
through to the real object; a `(+1)` reference reserves a new generation the same way `ADDGDG`
does, since opening a `(+1)` target for output is how a job would get the generation it is about
to write.

## What this is not

No real object is read off a system, nothing is diffed against PUB400, and no fidelity claim is
made here the way the rest of Silverlake's docs make for captured screens and refusal wording.
This exists to let the syntax and the commit/roll-off model be tried for free, before anyone pays
for the native product that runs the same commands on real IBM i hardware.

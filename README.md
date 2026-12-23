# cad-assembly

Build CAD assemblies in Python and export them as
[STEP](https://en.wikipedia.org/wiki/ISO_10303) files.

STEP (ISO 10303) is the standard file format for exchanging 3D models between
CAD programs. A STEP file can hold more than shapes: it can say which parts a
product consists of, where each one goes, and what its part number is.

The goal of cad-assembly is to write such files from Python code, with the full
product structure. You make the parts in a CAD library; cad-assembly combines
them into a tree with names, positions, colours and product data, and writes the
STEP file.

It is developed alongside [solidfunc](https://github.com/DavidMStraub/solidfunc),
but doesn't depend on it. It is also meant to show that assemblies need not be
tied to one CAD library or geometry kernel: cad-assembly is pure Python, has no
dependencies, and takes parts from
[any library that exports STEP](#which-parts-can-be-used).

**Status:** early development, not on PyPI yet.

## Example

An axle with two wheels, used twice in a car. The parts are made with
solidfunc:

```python
import solidfunc as sf
from cad_assembly import Location, Product, export_step, node

wheel = sf.cylinder(diameter=60, height=10)
body = sf.box(size_x=200, size_y=80, size_z=30)
upright = Location.rotation((1, 0, 0), 90)

axle = node(
    name="axle",
    product=Product(number="A-100", revision="B"),
    children=[
        node(wheel, name="left", location=Location.translation(0, -45, 0) * upright),
        node(wheel, name="right", location=Location.translation(0, 55, 0) * upright),
    ],
)
car = node(
    name="car",
    color="#336699",
    children=[
        node(body, name="body"),
        node(axle, name="front", location=Location.translation(70, 0, 0)),
        node(
            axle, name="rear", location=Location.translation(-70, 0, 0), color="black"
        ),
    ],
)

export_step(car, "car.step")
```

## STEP export

`export_step(tree, path)` writes a file, and `to_step(tree)` returns its bytes.
Files use AP242, the current version of STEP for mechanical design. Positions
are in millimetres, and each part keeps the unit of its own data.

- **Structure:** subassemblies stay subassemblies. The car above has two
  occurrences, "front" and "rear", of one product, "axle".
- **Shared geometry:** the wheel is in the file once, although the car has four.
- **Colours:** a node without a colour has its parent's. The same part can have
  different colours in different places, as the wheels do here, but not every
  program shows them: FreeCAD 1.1 and build123d give all four wheels one colour.
- **Product data:** part numbers, revisions, descriptions and your own
  properties, for parts and assemblies.
- **Geometry:** each part's own STEP data is copied into the file, not
  converted.

CadQuery 2.8 can't import a file that uses a subassembly more than once, such as
this one, whichever program wrote it.

## Product data

```python
screw = Product(
    name="Hex screw",
    number="M8-20",
    revision="C",
    description="Hex screw M8 x 20",
    properties={"material": "A2-70", "mass_g": 12.4, "purchased": True},
)
node(part, name="top left", product=screw)
```

Product data describes the part, not one place where it is used, so giving it on
one of the part's nodes is enough. On a node with children, it describes the
assembly. Two different parts can't have the same number.

## Building assemblies

- `node(part, name=, location=, color=, children=, product=)` makes a node. The
  part can be another node, which makes it a subassembly. Nodes are immutable;
  change them with `dataclasses.replace`. Siblings need different names.
- `Location` is a rotation and a translation. Make one with `translation`,
  `rotation` (in degrees) or `frame`, and combine them with `*`.
- Colours are `"#rrggbb"`, `"#rrggbbaa"`, basic CSS names, or sRGB floats from
  0 to 1.
- `car / "front" / "left"` is the left wheel of the front axle.
- `walk(car)` lists every part with its final position and colour.

`print(car)` shows the tree, and so do Jupyter notebooks:

```text
car  #336699
├─ body
├─ front → axle  [A-100 rev B]  at (70, 0, 0)
│  ├─ left  at (0, -45, 0)  turned 90° about x
│  └─ right  at (0, 55, 0)  turned 90° about x
└─ rear → axle  [A-100 rev B]  at (-70, 0, 0)  #000000
   └─ (as above)
```

To see it in 3D in VS Code, install the
[OCP CAD Viewer](https://github.com/bernhard-42/vscode-ocp-cad-viewer) and
`pip install ocp-vscode ocp-viewer-cadinterface`:

```python
from ocp_vscode import show

show(car)
```

[examples/car.py](examples/car.py) does both for the car above.

## Which parts can be used

**STEP files,** of single parts or whole assemblies. This is how to use parts from
CadQuery and build123d, whose files are tested. Files from other programs should
work too:

```python
from cad_assembly import import_step

bd.export_step(bracket, "bracket.step")  # build123d
cq.exporters.export(plate, "plate.step")  # CadQuery

node(import_step("bracket.step"), name="bracket")
```

- The file must have one top-level product.
- An assembly becomes a tree with the names, positions, colours and product data
  in the file. `print` shows it, and `/` and `walk` work on it.
- If the structure can't be read, there is a warning and the whole file becomes
  one part. Exporting that keeps its structure.
- Colours in the file win over those of nodes above. To change one, use
  `dataclasses.replace(part, color=...)`. Colours of single faces always stay.
- Notes, dimensions and tolerances that belong to several parts of an assembly are
  lost.

**Objects from a library that supports it, directly.** They need to implement
[`__cad_interface__`](https://github.com/DavidMStraub/cad-interface), a proposed
protocol for exchanging shapes between Python CAD libraries, and offer the
`"step"` format. solidfunc does; CadQuery and build123d currently don't.

Assemblies implement the protocol too, and `from_cad_interface(obj)` reads a
shape or an assembly from any object that does.

## Development

```bash
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

The development environment includes solidfunc, CadQuery, build123d and
OpenCASCADE, to test with real parts and to read the exported files back, and the
Python side of the OCP CAD Viewer.

## License

MIT

# cad-assembly

Build and change CAD assemblies in Python, and export them as
[STEP](https://en.wikipedia.org/wiki/ISO_10303) files.

STEP (ISO 10303) is the standard file format for exchanging 3D models between
CAD programs. Besides shapes, a STEP file can contain the structure of a product:
its parts, their positions and their part numbers.

cad-assembly builds such files from Python code. You make the parts with a CAD
library and arrange them in a tree with names, positions, colours and product
data.

It can also [read an existing STEP assembly](#changing-assemblies), so that you can
move, replace or recolour its parts and write it again. The shapes themselves are
copied unchanged, so no geometry kernel is needed.

The package is written in pure Python and has no dependencies. It was developed
together with [solidfunc](https://github.com/DavidMStraub/solidfunc), but works
with [any library that exports STEP](#which-parts-can-be-used), whatever geometry
kernel that uses.

It is in early development. Install it with

```bash
pip install cad-assembly
```

## Example

This car uses the same axle, with two wheels, at the front and at the rear. The
parts are made with solidfunc.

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
are in millimetres. Each part keeps the unit of its own data.

- Subassemblies are kept. In the file above, "front" and "rear" are two
  occurrences of the product "axle".
- The geometry of a part that is used several times, such as the wheel, is
  written once.
- A node without a colour has the colour of its parent. The same part can have
  different colours in different places, though not every program shows them.
- Parts and assemblies can have part numbers, revisions, descriptions and custom
  properties.
- The STEP data of each part is copied into the file without conversion.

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

Product data belongs to the part, so it is enough to give it on one of the part's
nodes. On a node with children, it describes the assembly. Two different parts
can't have the same number.

## Building assemblies

- `node(part, name=, location=, color=, children=, product=)` makes a node. The
  part can be another node, which is then placed there with everything in it. A
  node has either a part or children. Siblings need different names.
- `Location` is a rotation and a translation. Make one with `translation`,
  `rotation` (in degrees) or `frame`, and combine them with `*`. Its `origin`,
  `x_dir`, `y_dir` and `z_dir` are the frame again.
- Colours are `"#rrggbb"`, `"#rrggbbaa"`, basic CSS names, or sRGB floats from
  0 to 1.
- `car["front/left"]` is the left wheel of the front axle. For names that contain
  a slash, use a tuple: `car["front", "left"]`.
- `car["front"].children` are the two wheels, and `car["front"].source` is the
  axle.
- `car.location_of("front/left")` is its position in the whole car, while
  `car["front/left"].location` is relative to the front axle.
- `car.walk()` goes through all parts, with their final positions and colours.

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

[examples/car.py](examples/car.py) prints and shows the car above.

## Changing assemblies

Nodes are immutable. These methods return a new tree:

```python
car = car.with_changes("front/left", color="red")
car = car.with_changes("rear", location=Location.translation(-90, 0, 0))
car = car.without("body")
```

A change applies to one place, even if the same axle is also used elsewhere. Moving
the whole axle or changing colours doesn't need a new part number, but adding a part
to it does:

```python
car = car.with_added("front", node(brake, name="brake"))
car = car.with_changes("front", product=Product(number="A-101"))
```

An assembly from another CAD program can be changed in the same way:

```python
from cad_assembly import import_step

printer = import_step("printer.step")
print(printer)
printer = printer.with_changes("gantry/motor", product=Product(number="M-42"))
export_step(printer, "printer2.step")
```

## Getting geometry out

This library doesn't compute geometry, so it can't give you the volume or the
faces of a part. Pick the part from the assembly and open it in a CAD library. For
build123d and CadQuery, write it to a file:

```python
from cad_assembly import export_step, import_step

car = import_step("car.step")
export_step(car["front/left"], "left.step")

wheel = bd.import_step("left.step")  # build123d
wheel = cq.importers.importStep("left.step")  # CadQuery
```

The part keeps its position in the assembly directly above it, here `front`.

solidfunc takes the part without a file, and without its position:

```python
wheel = solidfunc.import_shape(car["front/left"].part)
```

To convert all parts at once, use `map_parts`. It calls a function once for each
part and keeps the names, positions, colours and product data:

```python
car = import_step("car.step").map_parts(solidfunc.import_shape)
```

This works with any function that takes a part and returns a part. Colours of
single faces are lost if the function doesn't keep them, as here.

## Which parts can be used

### STEP files

`import_step(path)` reads a part or an assembly from a STEP file, and
`from_step(data)` from its bytes. This is the way to use parts from CadQuery and
build123d. Files from both are tested, and so are large assemblies from Fusion.
Files from other programs should work too.

```python
bd.export_step(bracket, "bracket.step")  # build123d
cq.exporters.export(plate, "plate.step")  # CadQuery

node(import_step("bracket.step"), name="bracket")
```

- The file must have one top-level product.
- An assembly becomes a tree with the names, positions, colours and product data
  in the file.
- If the structure of an assembly can't be read, the whole file becomes one part,
  with a warning. Its structure is still exported.
- Colours in the file take precedence over the colours of parent nodes. Colours
  of single faces can't be changed.
- An assembly that has bodies of its own beside its parts, as in files from
  Fusion, gets one more child with those bodies.
- Notes, dimensions and tolerances that belong to several parts of an assembly are
  lost.

### Python objects

`node` also accepts objects that implement
[`__cad_interface__`](https://github.com/DavidMStraub/cad-interface) and offer the
`"step"` format, such as parts from solidfunc. This is a proposed protocol for
exchanging shapes between Python CAD libraries.

Assemblies implement the protocol too, and `from_cad_interface(obj)` reads a
shape or an assembly from any object that does.

An assembly from another library can be used as a part. In the tree it counts as
one part: `print`, paths, `walk` and `map_parts` don't look inside, so
`map_parts(solidfunc.import_shape)` would fuse it into one shape. Exported files do
contain its structure. To work with its parts, read it first, and say which
format you need, because the shapes are kept in that format only:

```python
gearbox = from_cad_interface(other, accept=["step"])
```

## Development

```bash
uv sync
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

The development environment includes solidfunc, CadQuery and build123d, which the
tests use to make parts, nanocct (Python bindings for OpenCASCADE), which reads
the exported files back, and the Python packages for the OCP CAD Viewer.

## License

MIT

"""Build the car from the README, print its tree and show it in 3D.

Open the OCP CAD Viewer in VS Code first, then run this file.
"""

import solidfunc as sf
from ocp_vscode import show

from cad_assembly import Location, Product, node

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

print(car)
show(car)

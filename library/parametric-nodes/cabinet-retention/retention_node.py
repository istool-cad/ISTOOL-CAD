"""Parametric candidate: welded lug with an interior-access retaining screw."""
from dataclasses import dataclass
import cadquery as cq


@dataclass(frozen=True)
class Retention:
    lug_width: float = 30
    lug_length: float = 30
    lug_thickness: float = 3
    lug_axis_from_edge: float = 16
    clearance_diameter: float = 4.5
    screw_diameter: float = 4
    screw_length: float = 25
    head_diameter: float = 8
    head_height: float = 3
    driver_diameter: float = 14
    driver_length: float = 60

    def validate(self, board_thickness):
        assert self.screw_diameter > 0
        assert self.clearance_diameter > self.screw_diameter
        assert (min(self.lug_axis_from_edge, self.lug_width-self.lug_axis_from_edge,
                    self.lug_length/2) > self.clearance_diameter/2)
        assert self.head_diameter > self.clearance_diameter
        assert self.driver_diameter >= self.head_diameter
        assert min(self.lug_thickness,self.head_height,self.driver_length)>0
        assert self.screw_length >= board_thickness+self.lug_thickness


def mount(board, seam_x, y, z, thickness, direction, spec):
    """Return update geometry; z is the bearing plane and x the existing ledge edge."""
    spec.validate(thickness)
    x=seam_x+direction*spec.lug_axis_from_edge
    left=min(seam_x,seam_x+direction*spec.lug_width)
    top=z+thickness
    def cylinder(d,h,base):
        return cq.Solid.makeCylinder(d/2,h,cq.Vector(x,y,base))
    lug=cq.Solid.makeBox(spec.lug_width,spec.lug_length,spec.lug_thickness,
                         cq.Vector(left,y-spec.lug_length/2,z-spec.lug_thickness))
    # Nominal 4 mm coaxial thread envelope, no helical thread or tap-drill modeled.
    lug=lug.cut(cylinder(spec.screw_diameter,spec.lug_thickness+2,z-spec.lug_thickness-1))
    bored=board.cut(cylinder(spec.clearance_diameter,thickness+2,z-1))
    screw=cylinder(spec.screw_diameter,spec.screw_length,top-spec.screw_length).fuse(
        cylinder(spec.head_diameter,spec.head_height,top)).clean()
    driver=cylinder(spec.driver_diameter,spec.driver_length,top+spec.head_height)
    return bored,lug,screw,driver,{"axis_mm":[x,y],"lug_xyz_mm":[left,y-spec.lug_length/2,z-spec.lug_thickness],
                                   "board_seat_z_mm":z,"board_top_z_mm":top}

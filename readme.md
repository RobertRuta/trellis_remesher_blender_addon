## Sketch-Remesher | Blender Addon [WIP]

**Auto detects creases on mesh surfaces, finds anchors, creates vertices at the anchors, edges between neighbouring anchors, and faces in anchor loops. Simple!**

This remesher is to serve as a solution to the ugly mesh topology characteristic of current 3D generative technologies, such as TRELLIS or Sparc3D.

This is a remesher catered towards the common failures observed in the outputs produced by state-of-the-art mesh generation deep learning models.

As a proof of concept, Sketch-Remesher is current being developed as a Blender addon.


### Target Features

- Generate 3D assets from text or image prompts directly in Blender. ✔️
- Automatically detect creases in mesh at various levels of details. ✔️
- Control mesh retopology with Blender's vertex paint brushes. ⚙️


### Pipeline Flow [WIP]

1. Generate mesh with TRELLIS inside of Blender (or just upload a mesh).

2. Find creases and anchors in generated surface
3. User guided crease cleanup and adjustment
4. Resultant mesh is nice a clean.
<div style="display: flex;">
  <img src="_gallery/remesher_poc_2.png" alt="Description of Image 1" style="width: 50%; margin-right: 10px;">
  <img src="_gallery/remesher_poc_3.png" alt="Description of Image 2" style="width: 50%;">
</div>


### Advantages Over Other Remeshers [WIP]

- No remeshing pipeline exists that specifically addresses the topological headaches of 3D generated meshes.
- Automated but artist friendly in usage and installation.
- Instant Meshes fail to repair holes in generated meshes.
- Most useful remeshers are closed source.

### Showcase

![Generated mesh pre-processing](_gallery/image1.png)
![Generated mesh crease detection](_gallery/image2.png)
// What kind of 3D does this browser window have?
//   none      - WebGL switched off (show a picture / a note instead)
//   software  - drawn on the CPU (SwiftShader / llvmpipe, e.g. Chromium on the Jetson with
//               --enable-unsafe-swiftshader): works, but heavy scenes stutter -> use "light mode"
//   gpu       - normal hardware 3D
export type GlKind = "none" | "software" | "gpu";

let cached: GlKind | null = null;

export function glKind(): GlKind {
  if (cached) return cached;
  try {
    const c = document.createElement("canvas");
    const gl = (c.getContext("webgl2") || c.getContext("webgl")) as WebGLRenderingContext | null;
    if (!gl) return (cached = "none");
    let renderer = "";
    const dbg = gl.getExtension("WEBGL_debug_renderer_info");
    if (dbg) renderer = String(gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || "");
    if (!renderer) renderer = String(gl.getParameter(gl.RENDERER) || "");
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    cached = /swiftshader|llvmpipe|softpipe|software/i.test(renderer) ? "software" : "gpu";
  } catch {
    cached = "none";
  }
  return cached;
}

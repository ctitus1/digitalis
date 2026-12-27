"""What every scene and effect needs of OpenGL: programs from source, arrays for uniforms, integers."""
from __future__ import annotations

import ctypes

from OpenGL import GL


def gl_int(v) -> int:
    """Return glGetIntegerv's one integer, which PyOpenGL gives as a number or an array of one."""
    try:
        return int(v)
    except TypeError:
        return int(v[0])


def compile_program(header: str, vs: str, fs: str, gs: str = "", varyings: tuple = ()) -> int:
    """Return a linked program. Raise RuntimeError with the driver's log if it won't build.

    Args:
        header: The #version line and the default precisions. With a geometry shader, GLES 3.0 is
            raised to 3.2, the first that has them.
        gs: The geometry shader, or "" for none.
        varyings: What the vertex shader hands back by transform feedback, in one buffer.
    """
    if gs:
        header = header.replace("#version 300 es", "#version 320 es")

    def one(src, kind):
        sh = GL.glCreateShader(kind)
        GL.glShaderSource(sh, header + src)
        GL.glCompileShader(sh)
        if not GL.glGetShaderiv(sh, GL.GL_COMPILE_STATUS):
            log = GL.glGetShaderInfoLog(sh)
            GL.glDeleteShader(sh)
            raise RuntimeError(log.decode(errors="replace") if isinstance(log, bytes) else str(log))
        return sh
    built: list[int] = []
    try:
        for src, kind in ((vs, GL.GL_VERTEX_SHADER), (gs, GL.GL_GEOMETRY_SHADER), (fs, GL.GL_FRAGMENT_SHADER)):
            if src:
                built.append(one(src, kind))
    except RuntimeError:
        for sh in built:
            GL.glDeleteShader(sh)
        raise
    p = GL.glCreateProgram()
    for sh in built:
        GL.glAttachShader(p, sh)
    if varyings:
        arr = (ctypes.c_char_p * len(varyings))(*[s.encode() for s in varyings])
        GL.glTransformFeedbackVaryings(p, len(varyings), ctypes.cast(arr, ctypes.POINTER(ctypes.POINTER(GL.GLchar))),
                                       GL.GL_INTERLEAVED_ATTRIBS)
    GL.glLinkProgram(p)
    for sh in built:
        GL.glDeleteShader(sh)
    if not GL.glGetProgramiv(p, GL.GL_LINK_STATUS):
        log = GL.glGetProgramInfoLog(p)
        GL.glDeleteProgram(p)
        raise RuntimeError(log.decode(errors="replace") if isinstance(log, bytes) else str(log))
    return p


class Floats:
    """Float arrays for glUniform*fv, one for each length, made once and filled again.

    One array can serve several uniforms because glUniform copies it at once. Making a new ctypes
    array for each uniform took much of a frame's time in Python.
    """

    def __init__(self):
        self._bufs: dict[int, object] = {}

    def __call__(self, values) -> object:
        values = values if isinstance(values, (list, tuple)) else list(values)
        n = len(values)
        buf = self._bufs.get(n)
        if buf is None:
            buf = self._bufs[n] = (GL.GLfloat * n)()
        buf[:] = values
        return buf

"""Allocate frontend-owned framebuffer objects; the context retains every handle."""

from ctypes import byref, c_uint


GL_UNSIGNED_BYTE = 0x1401
GL_TEXTURE_2D = 0x0DE1
GL_RGBA = 0x1908
GL_RGBA8 = 0x8058
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_LINEAR = 0x2601
GL_FRAMEBUFFER = 0x8D40
GL_COLOR_ATTACHMENT0 = 0x8CE0
GL_RENDERBUFFER = 0x8D41
GL_DEPTH24_STENCIL8 = 0x88F0
GL_DEPTH_STENCIL_ATTACHMENT = 0x821A
GL_FRAMEBUFFER_COMPLETE = 0x8CD5


def create_frontend_read_fbo(self, opengl32):
    fbo = c_uint(0)
    self.glGenFramebuffers(1, byref(fbo))
    self.frontend_read_fbo = int(fbo.value)
    from wgl_safety import checked

    checked("allocate frontend_read_fbo", self.frontend_read_fbo)

    self.glBindFramebuffer(GL_FRAMEBUFFER, self.frontend_read_fbo)
    self.glFramebufferTexture2D(
        GL_FRAMEBUFFER,
        GL_COLOR_ATTACHMENT0,
        GL_TEXTURE_2D,
        self.color_tex,
        0,
    )

    status = int(self.glCheckFramebufferStatus(GL_FRAMEBUFFER))
    if status != GL_FRAMEBUFFER_COMPLETE:
        raise RuntimeError(f"Shared frontend FBO incomplete: 0x{status:04X}")
    from wgl_safety import gl_checked

    gl_checked(opengl32, "_create_frontend_read_fbo")


def create_color_texture(self, opengl32):
    tex = c_uint(0)
    self.glGenTextures(1, byref(tex))
    self.color_tex = int(tex.value)
    from wgl_safety import checked

    checked("allocate color_tex", self.color_tex)
    self.glBindTexture(GL_TEXTURE_2D, self.color_tex)
    self.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR)
    self.glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR)
    self.glTexImage2D(
        GL_TEXTURE_2D,
        0,
        GL_RGBA8,
        self.width,
        self.height,
        0,
        GL_RGBA,
        GL_UNSIGNED_BYTE,
        None,
    )
    from wgl_safety import gl_checked

    gl_checked(opengl32, "_create_color_texture")


def create_depth_stencil(self, opengl32):
    rb = c_uint(0)
    self.glGenRenderbuffers(1, byref(rb))
    self.depth_stencil_rb = int(rb.value)
    from wgl_safety import checked

    checked("allocate depth_stencil_rb", self.depth_stencil_rb)
    self.glBindRenderbuffer(GL_RENDERBUFFER, self.depth_stencil_rb)
    self.glRenderbufferStorage(
        GL_RENDERBUFFER,
        GL_DEPTH24_STENCIL8,
        self.width,
        self.height,
    )
    from wgl_safety import gl_checked

    gl_checked(opengl32, "_create_depth_stencil")


def create_core_framebuffer(self, opengl32):
    fbo = c_uint(0)
    self.glGenFramebuffers(1, byref(fbo))
    self.fbo = int(fbo.value)
    from wgl_safety import checked

    checked("allocate fbo", self.fbo)
    self.glBindFramebuffer(GL_FRAMEBUFFER, self.fbo)
    self.glFramebufferTexture2D(
        GL_FRAMEBUFFER,
        GL_COLOR_ATTACHMENT0,
        GL_TEXTURE_2D,
        self.color_tex,
        0,
    )
    self.glFramebufferRenderbuffer(
        GL_FRAMEBUFFER,
        GL_DEPTH_STENCIL_ATTACHMENT,
        GL_RENDERBUFFER,
        self.depth_stencil_rb,
    )

    status = int(self.glCheckFramebufferStatus(GL_FRAMEBUFFER))
    if status != GL_FRAMEBUFFER_COMPLETE:
        raise RuntimeError(f"OpenGL FBO incomplete: 0x{status:04X}")

    self.glBindFramebuffer(GL_FRAMEBUFFER, self.fbo)
    from wgl_safety import gl_checked

    gl_checked(opengl32, "_create_core_framebuffer")

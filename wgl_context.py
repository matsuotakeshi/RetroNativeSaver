"""Win32 OpenGL context and framebuffer resource ownership."""

import ctypes
from ctypes import CFUNCTYPE, POINTER, byref, c_int, c_uint, c_void_p

from libretro_abi import RETRO_HW_CONTEXT_OPENGL, RETRO_HW_CONTEXT_OPENGL_CORE, decode_cstr
from win32_abi import HDC, HGLRC, PIXELFORMATDESCRIPTOR, WS_POPUP
from win32_runtime import gdi32, kernel32, opengl32, user32


PFD_TYPE_RGBA = 0
PFD_MAIN_PLANE = 0
PFD_DOUBLEBUFFER = 0x00000001
PFD_DRAW_TO_WINDOW = 0x00000004
PFD_SUPPORT_OPENGL = 0x00000020
WGL_CONTEXT_MAJOR_VERSION_ARB = 0x2091
WGL_CONTEXT_MINOR_VERSION_ARB = 0x2092
WGL_CONTEXT_FLAGS_ARB = 0x2094
WGL_CONTEXT_PROFILE_MASK_ARB = 0x9126
WGL_CONTEXT_CORE_PROFILE_BIT_ARB = 0x00000001
WGL_CONTEXT_COMPATIBILITY_PROFILE_BIT_ARB = 0x00000002

GL_BACK = 0x0405
GL_BGRA = 0x80E1
GL_UNSIGNED_BYTE = 0x1401
GL_PACK_ALIGNMENT = 0x0D05
GL_TEXTURE_2D = 0x0DE1
GL_RGBA = 0x1908
GL_RGBA8 = 0x8058
GL_TEXTURE_MIN_FILTER = 0x2801
GL_TEXTURE_MAG_FILTER = 0x2800
GL_LINEAR = 0x2601
GL_FRAMEBUFFER = 0x8D40
GL_READ_FRAMEBUFFER = 0x8CA8
GL_COLOR_ATTACHMENT0 = 0x8CE0
GL_RENDERBUFFER = 0x8D41
GL_DEPTH24_STENCIL8 = 0x88F0
GL_DEPTH_STENCIL_ATTACHMENT = 0x821A
GL_FRAMEBUFFER_COMPLETE = 0x8CD5
GL_READ_FRAMEBUFFER_BINDING = 0x8CAA
GL_READ_BUFFER = 0x0C02
GL_VENDOR = 0x1F00
GL_RENDERER = 0x1F01
GL_VERSION = 0x1F02


class WGLHardwareContext:
    """
    Hidden WGL context + libretro-compatible offscreen FBO.

    Supports both:
      - legacy/compat OpenGL contexts (Flycast)
      - OpenGL Core Profile via WGL_ARB_create_context (Dolphin/glcore)
    """

    def __init__(
        self,
        width=640,
        height=480,
        context_type=RETRO_HW_CONTEXT_OPENGL,
        version_major=0,
        version_minor=0,
        debug_context=False,
    ):
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.context_type = int(context_type)
        self.version_major = int(version_major or 0)
        self.version_minor = int(version_minor or 0)
        self.debug_context = bool(debug_context)
        self.created_version = None

        self.hwnd = None
        self.hdc = None

        self.core_hglrc = None
        self.frontend_hglrc = None
        self.shared_context_enabled = False
        self._wgl_create_context_attribs = None

        self.fbo = 0
        self.color_tex = 0
        self.depth_stencil_rb = 0
        self.frontend_read_fbo = 0

        self._gl = {}
        self._bootstrap_hglrc = None
        self._ready = False

    @property
    def hglrc(self):
        return self.core_hglrc

    def _create_window_and_pixel_format(self):
        hinst = kernel32.GetModuleHandleW(None)
        self.hwnd = user32.CreateWindowExW(
            0,
            "STATIC",
            "Retro Native Saver HW",
            WS_POPUP,
            0,
            0,
            self.width,
            self.height,
            None,
            None,
            hinst,
            None,
        )
        if not self.hwnd:
            raise ctypes.WinError()

        self.hdc = user32.GetDC(self.hwnd)
        if not self.hdc:
            raise ctypes.WinError()

        pfd = PIXELFORMATDESCRIPTOR()
        pfd.nSize = ctypes.sizeof(PIXELFORMATDESCRIPTOR)
        pfd.nVersion = 1
        pfd.dwFlags = PFD_DRAW_TO_WINDOW | PFD_SUPPORT_OPENGL | PFD_DOUBLEBUFFER
        pfd.iPixelType = PFD_TYPE_RGBA
        pfd.cColorBits = 32
        pfd.cAlphaBits = 8
        pfd.cDepthBits = 24
        pfd.cStencilBits = 8
        pfd.iLayerType = PFD_MAIN_PLANE

        pf = gdi32.ChoosePixelFormat(self.hdc, byref(pfd))
        if not pf:
            raise RuntimeError("ChoosePixelFormat() failed for WGL context")
        if not gdi32.SetPixelFormat(self.hdc, pf, byref(pfd)):
            raise RuntimeError("SetPixelFormat() failed for WGL context")

    def _load_wgl_create_context_attribs(self):
        addr = opengl32.wglGetProcAddress(b"wglCreateContextAttribsARB")
        value = int(ctypes.cast(addr, c_void_p).value or 0) if addr else 0
        if value in (0, 1, 2, 3, ctypes.c_void_p(-1).value):
            return None

        fn_type = ctypes.WINFUNCTYPE(
            HGLRC,
            HDC,
            HGLRC,
            POINTER(c_int),
        )
        self._wgl_create_context_attribs = fn_type(value)
        return self._wgl_create_context_attribs

    def _create_attrib_context(self, share_context=None):
        creator = self._wgl_create_context_attribs
        if creator is None:
            raise RuntimeError(
                "wglCreateContextAttribsARB unavailable; cannot create OpenGL Core Profile context"
            )

        requested = (
            self.version_major or 3,
            self.version_minor or 3,
        )

        # RetroArch's glcore driver tries to use the highest desktop
        # Core Profile available even when the core only requests a
        # minimum version (Dolphin asks for 3.3; Intel returns 4.6).
        candidates = [
            (4, 6),
            (4, 5),
            (4, 4),
            (4, 3),
            (4, 2),
            (4, 1),
            (4, 0),
            (3, 3),
        ]

        # Never fall below the core's requested minimum.
        req_num = requested[0] * 100 + requested[1]
        candidates = [v for v in candidates if v[0] * 100 + v[1] >= req_num]
        if requested not in candidates:
            candidates.append(requested)

        last_error = None
        for major, minor in candidates:
            attrs = [
                WGL_CONTEXT_MAJOR_VERSION_ARB,
                major,
                WGL_CONTEXT_MINOR_VERSION_ARB,
                minor,
            ]

            if self.context_type == RETRO_HW_CONTEXT_OPENGL_CORE:
                attrs += [
                    WGL_CONTEXT_PROFILE_MASK_ARB,
                    WGL_CONTEXT_CORE_PROFILE_BIT_ARB,
                ]

            attrs += [0]
            arr = (c_int * len(attrs))(*attrs)

            ctx = creator(
                self.hdc,
                share_context if share_context else None,
                arr,
            )
            if ctx:
                self.created_version = (major, minor)
                return ctx

            last_error = f"{major}.{minor}"

        raise RuntimeError(
            "wglCreateContextAttribsARB() failed for all "
            f"Core Profile candidates >= {requested[0]}.{requested[1]} "
            f"(last={last_error})"
        )

    def create(self):
        if self._ready:
            return
        if self.hwnd or self.hdc or self.core_hglrc or self.frontend_hglrc or self._bootstrap_hglrc:
            raise RuntimeError("WGL resources from an incomplete creation must be closed first")
        try:
            self._create_window_and_pixel_format()
            self._create_core_context()
            self._init_gl_functions()
            self._create_offscreen_fbo()
            self._log_context_created()
            self._ready = True
        except Exception:
            self.close()
            raise

    def make_current(self):
        if not self.hdc or not self.core_hglrc:
            return False
        return bool(opengl32.wglMakeCurrent(self.hdc, self.core_hglrc))

    def make_frontend_current(self):
        if self.shared_context_enabled and self.hdc and self.frontend_hglrc:
            return bool(opengl32.wglMakeCurrent(self.hdc, self.frontend_hglrc))
        return self.make_current()

    def enable_shared_context(self):
        from wgl_safety import checked

        if self.shared_context_enabled:
            return True
        if not self.hdc or not self.core_hglrc:
            return False
        try:
            self.frontend_hglrc = self._create_shared_frontend_context()
            self.shared_context_enabled = True
            checked("activate shared frontend", self.make_frontend_current())
            self._create_frontend_read_fbo()
            checked("restore core context", self.make_current())
            print(
                f"[hw] shared WGL context enabled coreFBO={self.fbo} readFBO={self.frontend_read_fbo}"
            )
            return True
        except Exception:
            self.close()
            raise

    def _create_shared_frontend_context(self):
        from wgl_safety import checked

        if self.context_type == RETRO_HW_CONTEXT_OPENGL_CORE:
            self.frontend_hglrc = self._create_attrib_context(share_context=self.core_hglrc)
        else:
            self.frontend_hglrc = checked(
                "wglCreateContext shared frontend", opengl32.wglCreateContext(self.hdc)
            )
            checked("wglShareLists", opengl32.wglShareLists(self.core_hglrc, self.frontend_hglrc))
        return self.frontend_hglrc

    def _create_frontend_read_fbo(self):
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

    def proc_address(self, name: bytes):
        if not name:
            return 0

        addr = opengl32.wglGetProcAddress(name)
        value = int(ctypes.cast(addr, c_void_p).value or 0) if addr else 0

        invalid = {
            0,
            1,
            2,
            3,
            ctypes.c_void_p(-1).value,
        }
        if value in invalid:
            addr = kernel32.GetProcAddress(c_void_p(opengl32._handle), name)
            value = int(ctypes.cast(addr, c_void_p).value or 0) if addr else 0

        return value

    def _load_gl(self, name, restype, *argtypes):
        key = name.decode("ascii") if isinstance(name, bytes) else str(name)
        bname = key.encode("ascii")
        addr = self.proc_address(bname)
        if not addr:
            raise RuntimeError(f"OpenGL function unavailable: {key}")
        fn = CFUNCTYPE(restype, *argtypes)(addr)
        self._gl[key] = fn
        return fn

    def _init_gl_functions(self):
        from wgl_bindings import bind_gl_functions

        bind_gl_functions(self)

    def _create_core_context(self):
        from wgl_safety import checked

        self._bootstrap_hglrc = checked(
            "wglCreateContext bootstrap", opengl32.wglCreateContext(self.hdc)
        )
        checked(
            "wglMakeCurrent bootstrap", opengl32.wglMakeCurrent(self.hdc, self._bootstrap_hglrc)
        )
        if self.context_type == RETRO_HW_CONTEXT_OPENGL_CORE:
            if not self._load_wgl_create_context_attribs():
                raise RuntimeError("WGL_ARB_create_context not available")
            self.core_hglrc = self._create_attrib_context()
            checked("wglMakeCurrent detach bootstrap", opengl32.wglMakeCurrent(None, None))
            checked("wglDeleteContext bootstrap", opengl32.wglDeleteContext(self._bootstrap_hglrc))
            self._bootstrap_hglrc = None
            checked("activate OpenGL Core context", self.make_current())
        else:
            self.core_hglrc = self._bootstrap_hglrc
            self._bootstrap_hglrc = None

    def _log_context_created(self):
        version = decode_cstr(opengl32.glGetString(GL_VERSION))
        vendor = decode_cstr(opengl32.glGetString(GL_VENDOR))
        renderer = decode_cstr(opengl32.glGetString(GL_RENDERER))

        profile_name = (
            "OpenGL Core" if self.context_type == RETRO_HW_CONTEXT_OPENGL_CORE else "OpenGL"
        )
        actual = (
            f"{self.created_version[0]}.{self.created_version[1]}"
            if self.created_version
            else "legacy"
        )
        print(
            f"[hw] WGL {profile_name} context created "
            f"{self.width}x{self.height} FBO={self.fbo} "
            f"requested={self.version_major}.{self.version_minor} "
            f"created={actual}"
        )
        print(f"[hw] GL version={version} vendor={vendor} renderer={renderer}")

    def _create_color_texture(self):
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

    def _create_depth_stencil(self):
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

    def _create_core_framebuffer(self):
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

    def _create_offscreen_fbo(self):
        from wgl_safety import checked

        checked("activate core for FBO allocation", self.make_current())

        self._create_color_texture()

        self._create_depth_stencil()

        self._create_core_framebuffer()

    def framebuffer_id(self):
        return int(self.fbo)

    def capture_bgra(self, width: int, height: int):
        w = max(1, min(int(width), self.width))
        h = max(1, min(int(height), self.height))
        if self.shared_context_enabled:
            return self._capture_shared_bgra(w, h)
        return self._capture_single_bgra(w, h)

    def _read_bgra_buffer(self, w, h):
        from wgl_safety import gl_checked

        gl_checked(opengl32, "prepare framebuffer readback")
        buf = (ctypes.c_ubyte * (w * h * 4))()
        opengl32.glReadPixels(
            0,
            0,
            w,
            h,
            GL_BGRA,
            GL_UNSIGNED_BYTE,
            ctypes.cast(buf, c_void_p),
        )
        gl_checked(opengl32, "glReadPixels")
        return buf

    def _capture_shared_bgra(self, w, h):
        from wgl_safety import checked
        from wgl_readback import readback_state

        checked("activate core for capture", self.make_current())
        opengl32.glFinish()
        try:
            checked("activate frontend for capture", self.make_frontend_current())
            with readback_state(self, opengl32):
                self.glBindFramebuffer(GL_READ_FRAMEBUFFER, self.frontend_read_fbo)
                opengl32.glReadBuffer(GL_COLOR_ATTACHMENT0)
                buf = self._read_bgra_buffer(w, h)
        finally:
            checked("restore core after capture", self.make_current())
        return bytes(buf), w, h

    def _capture_single_bgra(self, w, h):
        from wgl_safety import checked
        from wgl_readback import readback_state

        checked("activate core for capture", self.make_current())
        with readback_state(self, opengl32):
            self.glBindFramebuffer(GL_READ_FRAMEBUFFER, self.fbo)
            opengl32.glFinish()
            opengl32.glReadBuffer(GL_COLOR_ATTACHMENT0)
            buf = self._read_bgra_buffer(w, h)
        return bytes(buf), w, h

    def close(self):
        from wgl_safety import close_resources

        return close_resources(self, opengl32, user32)

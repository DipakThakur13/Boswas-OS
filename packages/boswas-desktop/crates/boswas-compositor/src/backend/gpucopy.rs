//! Monitors on a second graphics device: the primary device draws their
//! frames, the second one shows a copy (gpus.rs, udev.rs).
//!
//! The primary draws an output's frame off screen, in the output's own
//! pixels and orientation, exactly as it would draw it for one of its own
//! monitors; the pixels are read back into memory ([`CopyTarget::draw`]),
//! and the second device puts them on its monitor with pixman, one to one,
//! from its own dumb buffers ([`CopyTarget::element`], drawn through a
//! scan-out output of scale 1 and no rotation that only the second
//! device's output manager sees).
//!
//! This is the path that works for every device with a display: one whose
//! own renderer cannot read the applications' buffers (another vendor's
//! GPU, a USB display adapter with no renderer at all, a driver whose EGL
//! will not import foreign buffers). It costs a read-back and a copy for
//! each frame of such a monitor; Smithay's multi-GPU renderer, which can
//! share buffers between devices directly, is the faster path for later.

use smithay::{
    backend::{
        allocator::Fourcc,
        renderer::{
            damage::OutputDamageTracker,
            element::{
                memory::{MemoryRenderBuffer, MemoryRenderBufferRenderElement},
                Kind, RenderElement, RenderElementStates,
            },
            Bind, Color32F, ExportMem, ImportMem, Offscreen, Renderer, Texture,
        },
    },
    output::{Mode as OutputMode, Output, PhysicalProperties, Scale, Subpixel},
    utils::{Buffer, Physical, Rectangle, Size, Transform},
};

/// One monitor of a second device: the frame the primary drew last, and
/// the output the second device's output manager draws it through.
pub struct CopyTarget {
    buffer: MemoryRenderBuffer,
    format: Fourcc,
    size: Size<i32, Physical>,
    /// Scale 1, no rotation, the monitor's mode: the copy is shown pixel
    /// for pixel. Never offered to clients (no global).
    scanout: Output,
}

impl CopyTarget {
    /// A target for a monitor named `name` in `mode`, whose pixels the
    /// primary reads back in `format`.
    pub fn new(name: &str, mode: OutputMode, format: Fourcc) -> Self {
        let scanout = Output::new(
            format!("{name} (copy)"),
            PhysicalProperties { size: (0, 0).into(), subpixel: Subpixel::Unknown, make: "Boswas".into(), model: "copy".into() },
        );
        scanout.change_current_state(Some(mode), Some(Transform::Normal), Some(Scale::Integer(1)), None);
        scanout.set_preferred(mode);
        let size = Size::from((mode.size.w, mode.size.h));
        let buffer = MemoryRenderBuffer::new(format, (size.w, size.h), 1, Transform::Normal, None);
        Self { buffer, format, size, scanout }
    }

    /// The output the second device's output manager draws through.
    pub fn scanout(&self) -> &Output {
        &self.scanout
    }

    /// The monitor changed its mode.
    pub fn set_mode(&mut self, mode: OutputMode) {
        self.scanout.change_current_state(Some(mode), None, None, None);
        self.size = Size::from((mode.size.w, mode.size.h));
        self.buffer = MemoryRenderBuffer::new(self.format, (self.size.w, self.size.h), 1, Transform::Normal, None);
    }

    /// Draws `elements` (an output's frame at `scale` and `transform`)
    /// with the primary device's renderer and keeps the pixels, which it
    /// reads back in `format`. Returns what the frame drew, for the
    /// presentation feedback and frame callbacks of the output.
    #[allow(clippy::too_many_arguments)]
    pub fn draw<R, T, E>(
        &mut self,
        renderer: &mut R,
        format: Fourcc,
        scale: f64,
        transform: Transform,
        elements: &[E],
        clear: Color32F,
    ) -> Result<RenderElementStates, String>
    where
        R: Renderer + Offscreen<T> + Bind<T> + ExportMem,
        R::TextureId: Texture + 'static,
        R::Error: std::fmt::Display,
        E: RenderElement<R>,
    {
        if format != self.format {
            self.format = format;
            self.buffer = MemoryRenderBuffer::new(format, (self.size.w, self.size.h), 1, Transform::Normal, None);
        }
        let size = self.size;
        let mut target: T = renderer.create_buffer(format, Size::from((size.w, size.h))).map_err(|e| e.to_string())?;
        let mut framebuffer = renderer.bind(&mut target).map_err(|e| e.to_string())?;
        let mut tracker = OutputDamageTracker::new(size, scale, transform);
        let result = tracker
            .render_output(renderer, &mut framebuffer, 0, elements, clear)
            .map_err(|e| e.to_string())?;
        let states = result.states;
        let full: Rectangle<i32, Buffer> = Rectangle::from_size(Size::from((size.w, size.h)));
        let mapping = renderer.copy_framebuffer(&framebuffer, full, format).map_err(|e| e.to_string())?;
        let pixels = renderer.map_texture(&mapping).map_err(|e| e.to_string())?;
        let (width, height) = (size.w.max(0) as usize, size.h.max(0) as usize);
        let row = width * 4;
        if height == 0 || pixels.len() < row * height {
            return Err(format!("the frame read back has {} bytes, not {}", pixels.len(), row * height));
        }
        let stride = pixels.len() / height;
        let mut context = self.buffer.render();
        context.draw(|memory| {
            let wanted = memory.len() / height;
            for y in 0..height {
                memory[y * wanted..y * wanted + row].copy_from_slice(&pixels[y * stride..y * stride + row]);
            }
            Ok::<_, String>(vec![full])
        })?;
        Ok(states)
    }

    /// The copy, as an element of the second device's renderer covering
    /// its whole monitor.
    pub fn element<R>(&self, renderer: &mut R) -> Result<MemoryRenderBufferRenderElement<R>, String>
    where
        R: Renderer + ImportMem,
        R::TextureId: Send + Clone + 'static,
        R::Error: std::fmt::Display,
    {
        MemoryRenderBufferRenderElement::from_buffer(renderer, (0.0, 0.0), &self.buffer, None, None, None, Kind::Unspecified)
            .map_err(|e| e.to_string())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use smithay::backend::renderer::{
        element::{solid::SolidColorRenderElement, Id},
        pixman::PixmanRenderer,
        utils::CommitCounter,
    };

    /// What a renderer shows of `elements` on a `size` monitor, as RGBA.
    fn picture<E: RenderElement<PixmanRenderer>>(renderer: &mut PixmanRenderer, size: Size<i32, Physical>, elements: &[E]) -> Vec<u8> {
        crate::backend::render_offscreen_as::<_, smithay::reexports::pixman::Image<'static, 'static>, _>(
            renderer,
            Fourcc::Argb8888,
            size,
            1.0,
            Transform::Normal,
            elements,
            Color32F::BLACK,
        )
        .unwrap()
    }

    fn rgba(bytes: &[u8], width: usize, x: usize, y: usize) -> [u8; 4] {
        let at = (y * width + x) * 4;
        [bytes[at], bytes[at + 1], bytes[at + 2], bytes[at + 3]]
    }

    #[test]
    fn a_second_device_shows_what_the_primary_drew_pixel_for_pixel() {
        // Two software devices: the primary draws, the second shows.
        let mut primary = PixmanRenderer::new().unwrap();
        let mut second = PixmanRenderer::new().unwrap();
        let mode = OutputMode { size: (64, 40).into(), refresh: 60_000 };
        let size: Size<i32, Physical> = Size::from((64, 40));
        let red = SolidColorRenderElement::new(Id::new(), Rectangle::new((0, 0).into(), (32, 40).into()), CommitCounter::default(), [1.0, 0.0, 0.0, 1.0], Kind::Unspecified);
        let blue = SolidColorRenderElement::new(Id::new(), Rectangle::new((32, 10).into(), (32, 10).into()), CommitCounter::default(), [0.0, 0.0, 1.0, 1.0], Kind::Unspecified);
        let scene = [blue, red];

        let mut target = CopyTarget::new("HDMI-A-2", mode, Fourcc::Argb8888);
        assert_eq!(target.scanout().current_scale().fractional_scale(), 1.0);
        assert_eq!(target.scanout().current_mode(), Some(mode));
        let states = target
            .draw::<_, smithay::reexports::pixman::Image<'static, 'static>, _>(
                &mut primary,
                Fourcc::Argb8888,
                1.0,
                Transform::Normal,
                &scene,
                Color32F::BLACK,
            )
            .unwrap();
        assert!(states.states.len() >= 2, "what the primary drew is known for the frame callbacks");

        // What the primary would show on a monitor of its own...
        let direct = picture(&mut primary, size, &scene);
        // ...and what the second device shows from the copy.
        let element = target.element(&mut second).unwrap();
        let shown = picture(&mut second, size, &[element]);
        assert_eq!(shown.len(), direct.len());
        assert_eq!(shown, direct, "the copy is exact");
        let w = 64;
        assert_eq!(rgba(&shown, w, 5, 5), [255, 0, 0, 255], "red on the left");
        assert_eq!(rgba(&shown, w, 40, 15), [0, 0, 255, 255], "blue on the right, from y 10 to 20");
        assert_eq!(rgba(&shown, w, 40, 30), [0, 0, 0, 255], "the clear colour elsewhere");

        // A new mode: a new buffer of that size.
        target.set_mode(OutputMode { size: (32, 20).into(), refresh: 60_000 });
        let states = target.draw::<_, smithay::reexports::pixman::Image<'static, 'static>, _>(
            &mut primary,
            Fourcc::Argb8888,
            1.0,
            Transform::Normal,
            &scene,
            Color32F::BLACK,
        );
        assert!(states.is_ok());
        let element = target.element(&mut second).unwrap();
        let small = picture(&mut second, Size::from((32, 20)), &[element]);
        assert_eq!(rgba(&small, 32, 5, 5), [255, 0, 0, 255]);
    }

    #[test]
    fn a_rotated_monitor_gets_its_frame_in_its_own_orientation() {
        // A portrait monitor: its mode is 40x64, the desktop sees 64x40
        // turned by 90 degrees. The copy is in the mode's orientation.
        let mut primary = PixmanRenderer::new().unwrap();
        let mut second = PixmanRenderer::new().unwrap();
        let mode = OutputMode { size: (40, 64).into(), refresh: 60_000 };
        let left = SolidColorRenderElement::new(Id::new(), Rectangle::new((0, 0).into(), (8, 40).into()), CommitCounter::default(), [0.0, 1.0, 0.0, 1.0], Kind::Unspecified);
        let mut target = CopyTarget::new("DP-3", mode, Fourcc::Argb8888);
        target
            .draw::<_, smithay::reexports::pixman::Image<'static, 'static>, _>(
                &mut primary,
                Fourcc::Argb8888,
                1.0,
                Transform::_90,
                &[left],
                Color32F::BLACK,
            )
            .unwrap();
        let element = target.element(&mut second).unwrap();
        let shown = picture(&mut second, Size::from((40, 64)), &[element]);
        let green = |x, y| rgba(&shown, 40, x, y) == [0, 255, 0, 255];
        // The green strip along the left of the desktop lies along one
        // short edge of the mode's buffer, not its long edge.
        let top = (0..40).filter(|x| green(*x, 2)).count();
        let bottom = (0..40).filter(|x| green(*x, 61)).count();
        let side = (0..64).filter(|y| green(2, *y)).count();
        assert!(top == 40 || bottom == 40, "a full short edge: top {top}, bottom {bottom}");
        assert!(side <= 8, "not the long edge: {side}");
    }
}

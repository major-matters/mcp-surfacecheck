shader_type canvas_item;
// 1994 Amber / Green Phosphor Scanline & Barrel Curvature Post-Process for BUREAU-OS v4.2

uniform sampler2D screen_tex : hint_screen_texture, filter_linear_mipmap;
uniform float scanline_strength : hint_range(0.0, 1.0) = 0.22;
uniform float curvature : hint_range(0.0, 0.1) = 0.025;
uniform float vignette_intensity : hint_range(0.0, 1.0) = 0.35;

vec2 curve_uv(vec2 uv) {
	uv = uv * 2.0 - 1.0;
	vec2 offset = abs(uv.yx) / vec2(6.0, 4.0);
	uv = uv + uv * offset * offset * (curvature * 40.0);
	return uv * 0.5 + 0.5;
}

void fragment() {
	vec2 cuv = curve_uv(SCREEN_UV);
	if (cuv.x < 0.0 || cuv.x > 1.0 || cuv.y < 0.0 || cuv.y > 1.0) {
		COLOR = vec4(0.02, 0.02, 0.02, 1.0);
	} else {
		vec4 col = texture(screen_tex, cuv);
		float scan = sin(cuv.y * 720.0 * 3.14159) * scanline_strength;
		col.rgb -= scan * 0.15;
		float vig = cuv.x * cuv.y * (1.0 - cuv.x) * (1.0 - cuv.y);
		col.rgb *= clamp(pow(16.0 * vig, vignette_intensity), 0.0, 1.0);
		COLOR = col;
	}
}

shader_type spatial;
render_mode skip_vertex_transform, specular_disabled, vertex_lighting;

uniform sampler2D albedo_tex : source_color, filter_nearest;
uniform sampler2D uv_hidden_tex : source_color, filter_nearest;
uniform float jitter_resolution : hint_range(64.0, 640.0) = 240.0;
uniform vec3 uv_light_world_pos = vec3(0.0);
uniform vec3 uv_light_forward = vec3(0.0, 0.0, -1.0);
uniform float uv_cone_cos = 0.88;
uniform float uv_active : hint_range(0.0, 1.0) = 0.0;

varying vec3 world_pos;

void vertex() {
	world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	vec4 clip_pos = PROJECTION_MATRIX * MODELVIEW_MATRIX * vec4(VERTEX, 1.0);
	clip_pos.xy = floor(clip_pos.xy / clip_pos.w * jitter_resolution) / jitter_resolution * clip_pos.w;
	POSITION = clip_pos;
}

void fragment() {
	vec4 base_col = texture(albedo_tex, UV);
	vec4 uv_col = texture(uv_hidden_tex, UV);
	vec3 to_frag = normalize(world_pos - uv_light_world_pos);
	float dist = length(world_pos - uv_light_world_pos);
	float spot = step(uv_cone_cos, dot(to_frag, normalize(uv_light_forward))) * (1.0 - smoothstep(1.5, 4.5, dist));
	float reveal = uv_active * spot * uv_col.a;
	ALBEDO = mix(base_col.rgb, uv_col.rgb, reveal);
	EMISSION = uv_col.rgb * reveal * 1.65;
}

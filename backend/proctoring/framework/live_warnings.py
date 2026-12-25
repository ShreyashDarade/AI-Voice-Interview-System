"""What a candidate is told the moment something is noted: what we saw and what to do. One short sentence each, never an accusation."""
from __future__ import annotations

WARNINGS: dict[str, str] = {
    'looking_down': 'You are looking down, away from the screen. Please look at the screen while you answer.',
    'gaze_off_screen': 'You are looking away from the screen. Please look at the screen while you answer.',
    'head_turned_away': 'Your head is turned away. Please face the screen.',
    'attention_wandering': 'You have looked away many times in the last seconds. Please keep your eyes on the screen.',
    'reading_pattern': 'It looks as if you are reading from somewhere else. Please answer in your own words.',
    'periodic_glance': 'You keep glancing at the same place. Please keep your eyes on the screen.',
    'phone_detected': 'A phone is in view. Phones are not allowed: please put it away.',
    'reference_material': 'A book, tablet or second screen is in view. Please remove it.',
    'multiple_faces': 'Another person is in view. You have to be alone.',
    'additional_person': 'Another person seems to be in the room. You have to be alone.',
    'second_voice': 'We heard another voice. Please answer by yourself.',
    'face_missing': 'We cannot see you. Please come back in front of the camera.',
    'face_out_of_frame': 'Your face is only partly in the picture. Please sit so that all of it is visible.',
    'camera_blocked': 'Your camera is covered. Please uncover it.',
    'poor_video_quality': 'The picture is too dark or blurry. Please turn on a light in front of you.',
    'video_missing': 'We are not receiving your camera picture. Please check your camera.',
    'tab_hidden': 'You switched to another tab. Please stay on this page.',
    'window_blur': 'You left this window. Please stay on this page.',
    'fullscreen_exit': 'You left full screen. Please go back to it.',
    'clipboard_paste': 'You pasted text. Please write your own answer.',
    'multiple_displays': 'A second display is connected. Please disconnect it.',
    'screen_share_stopped': 'Your screen is no longer shared. Please share it again.',
    'screen_share_partial': 'You are sharing only a window. Please share the entire screen.',
    'side_camera_missing': 'Your phone is not filming any more. Please check that its page is still open.',
    'identity_changed': 'A different person seems to be in front of the camera.',
    'virtual_camera': 'Please use your real camera, without extra camera software.',
}


def warning_for(kind: str, times: int) -> str | None:
    """None for what a person could not act on, or what we do not reveal."""
    text = WARNINGS.get(kind)
    return text and (f'{text} This was noted {times} times.' if times >= 3 else text)

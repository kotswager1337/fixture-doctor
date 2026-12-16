extends Node

func _ready():
    if FileAccess.get_file_as_string("res://runtime.json").is_empty():
        push_error("Missing runtime.json")
        get_tree().quit(17)
        return
    print("FIXTURE_DOCTOR_READY")
    if OS.has_feature("web"):
        JavaScriptBridge.eval("globalThis.fixtureDoctorReady = true;")

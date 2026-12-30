import hashlib
import json
import posixpath
import re
import stat
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote, urlsplit


from .gdscript import script_declarations
from .graph import PropertyUse, Reference, resource_name


SHADER_SUFFIXES = {".gdshader", ".gdshaderinc"}
MAX_SOURCE_BYTES = 16 * 1024 * 1024
SOURCE_SUFFIXES = {".tscn", ".tres", ".gd", ".gltf"} | SHADER_SUFFIXES
EXCLUDED = {".git", ".godot"}
SCOPE = {
    "engine": "Godot 4",
    "resource_headers": [".tscn", ".tres"],
    "gdscript_calls": ["load", "preload"],
    "project_settings": ["application/run/main_scene", "application/config/icon", "autoload/*",
                         "internationalization/locale/translation_remaps"],
    "excluded_directories": sorted(EXCLUDED),
    "follows_redirections": False,
    "uid_evidence": "tracked or local .uid sidecars beside regular resources",
}
RESOURCE_HEADER = re.compile(r"^\[\s*ext_resource\b")
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|[\w/]+|[^\s]')
SETTING = re.compile(r"^(run/main_scene|config/icon)(?![\w/])\s*=\s*(.*)$")
ESCAPES = {"\\": "\\", '"': '"', "n": "\n", "r": "\r", "t": "\t"}
UID = re.compile(r"uid://[a-z0-9]+")
MACHINE_PATH = re.compile(r"^(?:[a-zA-Z]:|[/\\])")
WINDOWS_FORBIDDEN = re.compile(r'[<>:"\\|?*\x00-\x1f]')


@dataclass(frozen=True)
class Finding:
    code: str
    source: str
    line: int
    reference: str
    hint: str
    severity: str
    found: str | None = None
    reference_type: str | None = None
    certainty: str = field(init=False)
    finding_id: str = field(init=False)

    def __post_init__(self):
        certainty = "confirmed" if self.severity == "problem" else "unverified"
        object.__setattr__(self, "certainty", certainty)
        identity = ("fixture-doctor-finding-v1", self.code, self.source, self.reference, self.reference_type)
        data = json.dumps(identity, ensure_ascii=True, separators=(",", ":")).encode("ascii")
        object.__setattr__(self, "finding_id", hashlib.sha256(data).hexdigest())


@dataclass
class Scan:
    files_scanned: int = 0
    references_checked: int = 0
    findings: list[Finding] = field(default_factory=list)
    uid_checks: list[dict] = field(default_factory=list)
    references: list[Reference] = field(default_factory=list)

    @property
    def exit_code(self):
        return max(({"scope": 0, "problem": 1, "error": 2}[item.severity]
                    for item in self.findings), default=0)


def redirected(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def tokens(line):
    result = []
    for token in TOKEN.findall(line):
        if token in {";", "#"}:
            break
        result.append(token)
    return result


def quoted(token):
    return len(token) >= 2 and token.startswith('"') and token.endswith('"')


def scene_instances(lines):
    instances = {}
    first_node = True
    for line in lines:
        tokens_in_line = tokens(line.strip())
        if tokens_in_line[:2] != ["[", "node"] or tokens_in_line[-1:] != ["]"]:
            continue
        attributes = tokens_in_line[2:-1]
        for index in range(len(attributes) - 5):
            if attributes[index:index + 4] != ["instance", "=", "ExtResource", "("]:
                continue
            ident, close = attributes[index + 4:index + 6]
            if quoted(ident) and close == ")":
                kind = "scene.inherited" if first_node and "parent" not in attributes else "scene.instance"
                instances.setdefault(ident[1:-1], kind)
        first_node = False
    return instances


def scene_annotations(lines, is_scene):
    declarations_by_id = {}
    animation_types = {}
    uses = defaultdict(list)
    inherited = is_scene and "scene.inherited" in scene_instances(lines).values()
    node = None
    for number, line in enumerate(lines, 1):
        parts = tokens(line.strip())
        if not parts:
            continue
        if parts[0] == "[":
            node = None
            if len(parts) < 3 or parts[-1] != "]":
                continue
            attributes = {}
            for index in range(2, len(parts) - 3):
                if parts[index + 1] == "=" and quoted(parts[index + 2]):
                    attributes[parts[index]] = parts[index + 2][1:-1]
            if parts[1] == "ext_resource" and "id" in attributes:
                declarations_by_id[attributes["id"]] = number
                if attributes.get("type") in {"Animation", "AnimationLibrary"}:
                    animation_types[number] = attributes["type"]
            if parts[1] == "node" and "name" in attributes:
                parent = attributes.get("parent")
                context = ("override" if inherited and parent is not None
                           and "type" not in attributes and "instance" not in parts else "assigned")
                name = attributes["name"]
                node = (f"{parent}/{name}" if parent not in {None, "."} else name, context)
            continue
        if node is None:
            continue
        match = re.fullmatch(r'\s*([\w/]+)\s*=\s*ExtResource\(\s*"([^"]+)"\s*\)\s*(?:;.*)?', line)
        if match and match[2] in declarations_by_id:
            name, context = node
            uses[declarations_by_id[match[2]]].append(PropertyUse(name, match[1], number, context))
    return uses, animation_types


def localization_declarations(lines):
    active = False
    mapping = []
    for number, line in enumerate(lines, 1):
        parts = tokens(line.strip())
        if not parts:
            continue
        if parts[0] == "[":
            active = parts == ["[", "internationalization", "]"]
            continue
        if not active:
            continue
        if parts[:2] == ["locale/translation_remaps", "="]:
            mapping = []
            parts = parts[2:]
            if not parts:
                yield number, "locale/translation_remaps", False, "localization.remap", None
                continue
        elif not mapping:
            continue
        mapping.extend((number, part) for part in parts)
        if mapping[-1][1] == "}":
            yield from parse_localization_mapping(mapping)
            mapping = []
    if mapping:
        yield mapping[0][0], "locale/translation_remaps", False, "localization.remap", None


def parse_localization_mapping(mapping):
    pattern = re.compile(r'^"(?P<base>.+)":PackedStringArray\((?P<alternatives>.*)\)$')
    if mapping[0][1] != "{":
        yield mapping[0][0], "locale/translation_remaps", False, "localization.remap", None
        return
    offset = 1
    while offset < len(mapping) - 1:
        number, raw = mapping[offset]
        close = next((index for index in range(offset, len(mapping)) if mapping[index][1] == ")"), None)
        if close is None:
            yield number, raw, False, "localization.remap", None
            return
        group = [part for _, part in mapping[offset:close + 1]]
        if not quoted(raw) or group[1:4] != [":", "PackedStringArray", "("]:
            yield number, raw, False, "localization.remap", None
            return
        alternatives = mapping[offset + 4:close]
        if len(alternatives) % 2 == 0 and alternatives:
            yield number, raw, False, "localization.remap", None
            return
        for index, (line, token) in enumerate(alternatives):
            if index % 2:
                if token != ",":
                    yield line, token, False, "localization.remap", None
                    return
            else:
                path, separator, locale = token[1:-1].rpartition(":") if quoted(token) else ("", "", "")
                valid = bool(separator and path.startswith("res://") and re.fullmatch(r"[a-zA-Z0-9_-]+", locale))
                yield line, path if valid else token, valid, f"localization.remap.{locale}" if valid else "localization.remap", None
        offset = close + 1
        if offset < len(mapping) - 1:
            if mapping[offset][1] != ",":
                yield number, raw, False, "localization.remap", None
                return
            offset += 1


def resource_headers(lines):
    pending = []
    first = 0
    for number, line in enumerate(lines, 1):
        parts = tokens(line.strip())
        if pending and parts[:1] == ["["]:
            yield first, " ".join(pending)
            pending = []
        if not pending and not RESOURCE_HEADER.match(line.strip()):
            continue
        if not pending:
            first = number
        pending.extend(parts)
        if pending and pending[-1] == "]":
            yield first, " ".join(pending)
            pending = []
    if pending:
        yield first, " ".join(pending)


def declarations(lines, settings, *, scene=False):
    if settings:
        yield from localization_declarations(lines)
    instances = scene_instances(lines) if scene else {}
    section = None
    source_lines = enumerate(lines, 1) if settings else resource_headers(lines)
    for number, line in source_lines:
        line = line.strip()
        if settings:
            if line.startswith("["):
                header = tokens(line)
                section = header[1] if len(header) == 3 and header[-1] == "]" else None
                continue
            if section == "autoload":
                parts = tokens(line)
                if parts:
                    valid = (len(parts) == 3 and parts[0].isidentifier() and parts[1] == "="
                             and quoted(parts[2]) and bool(parts[2][1:-1].removeprefix("*")))
                    yield number, parts[2][1:-1] if valid else line, valid, "project.autoload", None
                continue
            match = SETTING.match(line) if section == "application" else None
            if match:
                parts = tokens(match[2])
                if len(parts) == 1 and quoted(parts[0]):
                    yield number, parts[0][1:-1], True, f"project.{match[1]}", None
                else:
                    yield number, line, False, f"project.{match[1]}", None
            elif section == "application":
                key = re.match(r"^(run/main_scene|config/icon)(?![\w/])", line)
                if key:
                    yield number, line, False, f"project.{key[1]}", None
            continue

        if not RESOURCE_HEADER.match(line):
            continue
        parts = tokens(line)
        attributes = parts[2:-1]
        values = {}
        valid = parts[-1:] == ["]"] and len(attributes) % 3 == 0
        for index in range(0, len(attributes) - 2, 3):
            key, equals, value = attributes[index:index + 3]
            if not key.isidentifier() or key in values or equals != "=" or not quoted(value):
                valid = False
                break
            values[key] = value[1:-1]
        if valid and ("path" in values or values.get("uid", "").startswith("uid://")):
            uid = values.get("uid") if "path" in values else None
            kind = instances.get(values.get("id"), "ext_resource") if values.get("type") == "PackedScene" else "ext_resource"
            yield number, values.get("path", values.get("uid")), True, kind, uid
        else:
            yield number, line, False, "ext_resource", None


SHADER_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*[\s\S]*?(?:\*/|\Z)')
SHADER_INCLUDE = re.compile(r'^\s*#\s*include\s+"((?:\\.|[^"\\])*)"\s*$')


def relative_resource(parent, path):
    return "res://" + posixpath.normpath(posixpath.join(parent, path))


def shader_declarations(lines, parent):
    text = "\n".join(lines)

    def mask(match):
        if match[0].startswith('"'):
            return match[0]
        return "".join("\n" if char == "\n" else " " for char in match[0])

    for number, line in enumerate(SHADER_TOKEN.sub(mask, text).split("\n"), 1):
        match = SHADER_INCLUDE.fullmatch(line)
        if match:
            path = match[1]
            if not path.startswith("res://") and not MACHINE_PATH.match(path):
                path = relative_resource(parent, path)
            yield number, path, True, "shader.include", None


def gltf_declarations(lines, parent):
    try:
        model = json.loads("\n".join(lines))
    except json.JSONDecodeError as error:
        yield error.lineno, "", False, "gltf.json", None
        return
    if not isinstance(model, dict):
        yield 1, "", False, "gltf.json", None
        return
    for field in ("buffers", "images"):
        items = model.get(field, [])
        if not isinstance(items, list):
            yield 1, field, False, "gltf.json", None
            continue
        for item in items:
            uri = item.get("uri") if isinstance(item, dict) else None
            if uri is None:
                continue
            if not isinstance(uri, str):
                yield 1, field, False, "gltf.json", None
                continue
            if uri.startswith("data:"):
                continue
            try:
                parsed = urlsplit(uri)
            except ValueError:
                yield 1, uri, False, "gltf.json", None
                continue
            if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment or parsed.path.startswith("/"):
                yield 1, uri, True, f"gltf.{field}", None
                continue
            yield 1, relative_resource(parent, unquote(parsed.path)), True, f"gltf.{field}", None


def enabled_plugins(lines):
    section = None
    for line in lines:
        fields = tokens(line.strip())
        if fields[:1] == ["["]:
            section = fields[1] if len(fields) == 3 else None
        elif section == "editor_plugins" and fields[:1] == ["enabled"]:
            if fields[:4] != ["enabled", "=", "PackedStringArray", "("] or fields[-1:] != [")"]:
                return None
            values = fields[4:-1]
            if values and (len(values) % 2 == 0 or any(not quoted(item) for item in values[::2])
                           or any(item != "," for item in values[1::2])):
                return None
            return {decode_path(item[1:-1]) for item in values[::2]}
    return set()


def plugin_declarations(lines, parent, activity):
    section = None
    kind = f"plugin.{activity}"
    for number, line in enumerate(lines, 1):
        fields = tokens(line.strip())
        if fields[:1] == ["["]:
            section = fields[1] if len(fields) == 3 else None
        elif section == "plugin" and fields[:1] == ["script"]:
            if len(fields) != 3 or fields[1] != "=" or not quoted(fields[2]):
                yield number, line, False, kind, None
                continue
            path = fields[2][1:-1]
            if not path.startswith("res://") and not MACHINE_PATH.match(path):
                path = relative_resource(parent, path)
            yield number, path, True, kind, None


def decode_path(raw):
    return re.sub(r"\\(.)", lambda match: ESCAPES.get(match[1], match[0]), raw)


def check_reference(root, raw, report, *, nested_projects=(), directory_cache=None):
    path = re.sub(r"\\(.)", lambda match: ESCAPES.get(match[1], match[0]), raw)
    if path.startswith("uid://"):
        report("UID_ONLY", "Supply a res:// file path to check this resource.", "scope")
        return False
    if MACHINE_PATH.match(path):
        report("MACHINE_PATH", "Use a project-relative res:// path.")
        return True
    if not path.startswith("res://"):
        report("UNSUPPORTED_PATH", "Only res:// file paths are checked.", "scope")
        return False

    segments = path[6:].split("/")
    depth = 0
    for segment in segments:
        if segment == "..":
            depth -= 1
            if depth < 0:
                report("OUTSIDE_PROJECT", "Keep the resource inside the project directory.")
                return True
        elif segment and segment != ".":
            depth += 1

    for segment in segments:
        if segment in {".", ".."}:
            continue
        if not segment:
            report("INVALID_PATH", "Use nonempty path segments and forward slashes.")
            return True
        if (segment.endswith((" ", ".")) or WINDOWS_FORBIDDEN.search(segment)
                or PureWindowsPath(segment).is_reserved()):
            report("INVALID_PATH", f"Rename {segment!r} to a filename supported on Windows.")
            return True

    current = root
    case_mismatch = False
    try:
        for segment in segments:
            if not current.is_dir():
                report("NOT_FILE", "A path component does not lead to a file.")
                return True
            if segment == ".":
                continue
            if segment == "..":
                current = current.parent
                continue
            folded = segment.casefold()
            if directory_cache is None:
                matches = sorted(entry for entry in current.iterdir() if entry.name.casefold() == folded)
            else:
                key = current.relative_to(root).as_posix()
                if key not in directory_cache:
                    by_name = defaultdict(list)
                    for entry in current.iterdir():
                        by_name[entry.name.casefold()].append(entry)
                    directory_cache[key] = by_name
                matches = sorted(directory_cache[key].get(folded, ()))
            if len(matches) > 1:
                names = ", ".join(sorted(entry.relative_to(root).as_posix() for entry in matches))
                report("CASE_CONFLICT", f"Several entries match this segment: {names}.")
                return True
            if not matches:
                report("MISSING_RESOURCE", f"No directory entry matches {segment!r}.")
                return True
            current = matches[0]
            info = current.lstat()
            if getattr(info, "st_gitlink", False):
                report("SUBMODULE_UNAVAILABLE", "The committed tree records a submodule pointer without its contents.",
                       "scope")
                return False
            if redirected(info):
                report("REDIRECTED_RESOURCE", "Point to a regular file without using a link or reparse point.")
                return True
            if current in nested_projects:
                report("OTHER_PROJECT_RESOURCE", "Keep this reference within the current Godot project.")
                return True
            if current.name.casefold() in EXCLUDED and stat.S_ISDIR(info.st_mode):
                report("EXCLUDED_RESOURCE", "Move the resource outside the excluded directory.", "scope")
                return False
            case_mismatch |= current.name != segment

        if not stat.S_ISREG(current.lstat().st_mode):
            report("NOT_FILE", "Point to a regular file.")
        elif case_mismatch:
            found = "res://" + current.relative_to(root).as_posix()
            report("CASE_MISMATCH", "Match the capitalization of each directory and file.", found=found)
    except OSError as error:
        report("READ_ERROR", error.strerror or "The resource path could not be inspected.", "error")
    return True


def scan(root, *, nested_projects=(), use_cache=True, parse_cache=None):
    result = Scan()
    directory_cache = {} if use_cache else None
    if use_cache and parse_cache is None:
        parse_cache = {}

    def add(code, location, hint, severity="problem", line=1, reference="", found=None, reference_type=None):
        source = location.relative_to(root).as_posix()
        result.findings.append(Finding(code, source, line, reference, hint, severity, found, reference_type))

    project = root / "project.godot"
    try:
        if redirected(root.lstat()) or not root.is_dir():
            raise ValueError("Choose a project directory without a link or reparse point.")
        if any(redirected(parent.lstat()) for parent in root.parents):
            raise ValueError("Choose a path whose parent directories are not redirected.")
        project_info = project.lstat()
        if not stat.S_ISREG(project_info.st_mode) or redirected(project_info):
            raise ValueError("project.godot must be a regular file.")
        if not any(entry.name == project.name for entry in root.iterdir()):
            raise ValueError("Use the exact filename project.godot.")
    except (OSError, ValueError) as error:
        hint = str(error) if isinstance(error, ValueError) else "Choose a directory with a readable project.godot file."
        add("INVALID_PROJECT", project, hint, "error")
        return result

    enabled = None
    pairs = []
    uid_by_path = {}
    paths_by_uid = defaultdict(list)

    def read(source):
        nonlocal enabled
        try:
            size = getattr(source.lstat(), "st_size", 0)
            if size > MAX_SOURCE_BYTES:
                add("SOURCE_TOO_LARGE", source, "Source exceeds the 16 MiB analysis limit.", "error")
                return
            contents = source.read_bytes()
            if len(contents) > MAX_SOURCE_BYTES:
                add("SOURCE_TOO_LARGE", source, "Source exceeds the 16 MiB analysis limit.", "error")
                return
        except OSError as error:
            add("READ_ERROR", source, error.strerror or "The source could not be read.", "error")
            return
        is_script = source.suffix.lower() == ".gd"
        settings = source == project
        shader = source.suffix.lower() in SHADER_SUFFIXES
        model = source.suffix.lower() == ".gltf"
        relative_source = source.relative_to(root).as_posix()
        plugin = source.name == "plugin.cfg" and relative_source.startswith("addons/")
        activity = ("unknown" if enabled is None else
                    "active" if "res://" + relative_source in enabled else "inactive") if plugin else None
        relative_parent = source.parent.relative_to(root).as_posix() if shader or model or plugin else None
        key = (settings, is_script, source.suffix.lower(), relative_parent, activity, contents)
        if not settings and parse_cache is not None and key in parse_cache:
            entries = parse_cache[key]
        else:
            try:
                lines = re.split(r"\r\n|\r|\n", contents.decode("utf-8-sig"))
            except UnicodeDecodeError as error:
                before_error = contents[:error.start]
                line = len(re.findall(rb"\r\n|\r|\n", before_error)) + 1
                add("READ_ERROR", source, "Save this source as UTF-8.", "error", line)
                return
            if settings:
                enabled = enabled_plugins(lines)
            if plugin:
                entries = tuple(plugin_declarations(lines, relative_parent, activity))
            elif shader:
                entries = tuple(shader_declarations(lines, relative_parent))
            elif model:
                entries = tuple(gltf_declarations(lines, relative_parent))
            elif is_script:
                entries = tuple(script_declarations(lines))
            else:
                entries = tuple(declarations(lines, settings, scene=source.suffix.lower() == ".tscn"))
            if parse_cache is not None and len(parse_cache) < 4096 and len(contents) <= 65536:
                parse_cache[key] = entries
        property_uses, animation_types, declaration_ends = {}, {}, {}
        if source.suffix.lower() in {".tscn", ".tres"}:
            property_uses, animation_types = scene_annotations(
                contents.decode("utf-8-sig").splitlines(), source.suffix.lower() == ".tscn",
            )
        if source.suffix.lower() in {".tscn", ".tres"}:
            raw_lines = contents.decode("utf-8-sig").splitlines()
            for start, _ in resource_headers(raw_lines):
                end = start
                while end <= len(raw_lines) and not raw_lines[end - 1].strip().endswith("]"):
                    if end > start and raw_lines[end - 1].lstrip().startswith("["):
                        break
                    end += 1
                if end > start and end <= len(raw_lines) and raw_lines[end - 1].strip().endswith("]"):
                    declaration_ends[start] = end
        result.files_scanned += 1
        for line, reference, valid, reference_type, uid in entries:
            def report(code, hint, severity="problem", found=None):
                if reference_type in {"plugin.inactive", "plugin.unknown"} and severity == "problem":
                    severity = "scope"
                    hint += " The add-on is inactive or its activity could not be verified."
                add(code, source, hint, severity, line, reference, found, reference_type)

            if not valid:
                if is_script:
                    report("DYNAMIC_REFERENCE", f"{reference_type}: supply one supported quoted path for static analysis.", "scope")
                else:
                    report("PARSE_ERROR", "Unchecked declaration. Supply a supported quoted Godot resource path.", "error")
                continue
            path = reference.removeprefix("*") if reference_type == "project.autoload" else reference
            decoded = decode_path(path)
            if decoded.startswith("res://"):
                try:
                    target = resource_name(decoded)
                except ValueError:
                    pass
                else:
                    if not any(part.casefold() in EXCLUDED for part in target.split("/")[:-1]):
                        result.references.append(Reference(source.relative_to(root).as_posix(), line, target,
                                                           reference_type, tuple(property_uses.get(line, ())),
                                                           animation_types.get(line), declaration_ends.get(line)))
            if uid is not None:
                pairs.append((source, line, path, uid))
            if check_reference(root, path, report, nested_projects=nested_projects, directory_cache=directory_cache):
                result.references_checked += 1

    read(project)
    directories = [root]
    while directories:
        directory = directories.pop()
        try:
            entries = list(directory.iterdir())
        except OSError as error:
            add("READ_ERROR", directory, error.strerror or "The directory could not be listed.", "error")
            continue
        regular = {}
        sidecars = []
        for entry in entries:
            try:
                info = entry.lstat()
            except OSError as error:
                add("READ_ERROR", entry, error.strerror or "The entry could not be inspected.", "error")
                continue
            if redirected(info):
                add("SKIPPED_REDIRECTION", entry, "Skipped a link or reparse point.", "scope")
            elif stat.S_ISDIR(info.st_mode):
                if entry in nested_projects:
                    add("SKIPPED_PROJECT", entry, "Skipped another Godot project's source files.", "scope")
                elif entry.name.casefold() in EXCLUDED:
                    add("SKIPPED_DIRECTORY", entry, "Skipped a project metadata directory.", "scope")
                else:
                    directories.append(entry)
            elif stat.S_ISREG(info.st_mode):
                regular[entry.name] = entry
                if entry.suffix.lower() in SOURCE_SUFFIXES or (
                    entry.name == "plugin.cfg" and entry.relative_to(root).parts[0] == "addons"
                ):
                    read(entry)
                if entry.name.endswith(".uid"):
                    sidecars.append(entry)
            elif entry.suffix.lower() in SOURCE_SUFFIXES:
                add("SKIPPED_SPECIAL_FILE", entry, "Skipped a non-regular file.", "scope")
        for sidecar in sidecars:
            resource = regular.get(sidecar.name.removesuffix(".uid"))
            if resource is None:
                continue
            try:
                uid = sidecar.read_bytes().decode("utf-8-sig").strip()
            except (OSError, UnicodeDecodeError):
                continue
            if UID.fullmatch(uid):
                path = "res://" + resource.relative_to(root).as_posix()
                uid_by_path[path] = uid
                paths_by_uid[uid].append(path)

    for source, line, raw, uid in sorted(pairs, key=lambda pair: (pair[0].relative_to(root), pair[1])):
        path = decode_path(raw)
        declared_uid = uid_by_path.get(path)
        mapped_paths = sorted(paths_by_uid.get(uid, ()))
        segments = path.removeprefix("res://").split("/")
        if not path.startswith("res://") or any(part in {"", ".", ".."} for part in segments) or not UID.fullmatch(uid):
            status = "insufficient_data"
        elif (declared_uid is not None and declared_uid != uid) or any(candidate != path for candidate in mapped_paths):
            status = "conflict"
            add("UID_CONFLICT", source, f"Committed or local UID evidence differs for {uid!r}.",
                line=line, reference=raw, reference_type="ext_resource")
        elif declared_uid == uid:
            status = "match"
        else:
            status = "insufficient_data"
        result.uid_checks.append({
            "source": source.relative_to(root).as_posix(), "line": line, "path": raw,
            "uid": uid, "status": status, "sidecar_uid": declared_uid, "uid_paths": mapped_paths,
            "ambiguous": len(mapped_paths) > 1,
        })
    result.findings.sort(key=lambda item: (item.source, item.line, item.code))
    return result

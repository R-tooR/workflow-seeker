from pathlib import Path
import os

class PathResolver:
    def __init__(self, session_id, home=Path.home()):
        self.session_id = session_id
        self.home = home

    def resolve_session_path(self):
        raise NotImplementedError("abstract method")

class KiroV2PathResolver(PathResolver):
    def __init__(self, session_id, home=Path.home()):
        super().__init__(session_id, home)

    def resolve_session_path(self):
        kiro_cli_path = (self.home.joinpath(".kiro").joinpath("sessions").joinpath("cli")
                         .joinpath(f"{self.session_id}.jsonl"))

        if kiro_cli_path.exists():
            print(f"{self.session_id}.jsonl found at {kiro_cli_path}")
            return kiro_cli_path


class KiroV3PathResolver(PathResolver):
    def __init__(self, session_id, home=Path.home()):
        super().__init__(session_id, home)

    def resolve_session_path(self):
        kiro_cli_nested_path = self.home.joinpath(".kiro").joinpath("sessions")
        target_dir = f"{self.session_id}"
        for dirpath, dirnames, filenames in kiro_cli_nested_path.walk(follow_symlinks=False):
            # Skip the flat `cli` directory: it was already checked above.
            if dirpath == kiro_cli_nested_path and "cli" in dirnames:
                dirnames.remove("cli")

            for dirname in dirnames:
                subdir_path = kiro_cli_nested_path.joinpath(dirname)
                for dirpath2, dirnames2, filenames2 in subdir_path.walk(follow_symlinks=False):
                    if target_dir in dirnames2:
                        target_path = subdir_path.joinpath(target_dir).joinpath("messages.jsonl")
                        print("================================================================")
                        print(f"Session info found at {target_path}")
                        print("================================================================")
                        return target_path


        return FileNotFoundError(f"{self.session_id}.jsonl not found")

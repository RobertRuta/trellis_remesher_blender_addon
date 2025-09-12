import importlib
import inspect
import pkgutil
from types import ModuleType
from typing import Iterable



def _hoist_class(target_module: ModuleType, cls):
    cls.__module__ = target_module.__name__
    target_module.__dict__[cls.__name__] = cls
    return cls



def iter_submodules(package: ModuleType) -> Iterable[ModuleType]:
    """
    Recursively discover all submodules and subpackages inside `package`.
    """
    package_path = package.__path__  # __path__ only exists on packages
    prefix = package.__name__ + "."

    for finder, name, is_pkg in pkgutil.walk_packages(package_path, prefix):
        module = importlib.import_module(name)
        yield module

        if is_pkg:
            # recurse — walk_packages handles recursion on its own,
            # so we just need to yield children.
            pass



def collect_and_hoist_from_modules(
    target_module: ModuleType, modules: Iterable[ModuleType], bpy_types
):
    # normalize bpy_types
    if isinstance(bpy_types, (list, tuple, set)):
        bpy_types = tuple(bpy_types)
    else:
        bpy_types = (bpy_types,)

    collected = []
    seen = set()

    for mod in modules:
        for _, cls in inspect.getmembers(mod, inspect.isclass):
            if cls.__module__ != mod.__name__:
                continue
            if not any(issubclass(cls, base) for base in bpy_types):
                continue
            if cls in seen:
                continue
            seen.add(cls)
            collected.append(_hoist_class(target_module, cls))

    return collected
# Packaging instructions

Ivy is packaged as a python "wheel".

## Building and uploading a wheel

1. Clone this repository with its submodules, install the system packages that
   `doc/install.md` lists, and run `pip install build wheel setuptools` and
   `python build_submodules.py`. With CMake 4 or later, set the environment
   variable `CMAKE_POLICY_VERSION_MINIMUM` to `3.5` first

2. Set the version number with `python scripts/bump_version.py <version>`. It
   changes `pyproject.toml`, commits the change and makes the tag `v<version>`.
   Pushing such a tag starts the workflow `.github/workflows/publish.yml`, which
   builds a source package and a pure-Python wheel with `python -m build` and
   uploads them to PyPI. Wheels for one platform come from the workflow
   `build-publish.yml`, which is started by hand, or from steps 3 and 4.

3. Build a wheel like this:

        $ python setup.py bdist_wheel --plat-name <platform-name>

    where `<platform-name>` is:

    - for linux: `manylinux1_x86_64`

            $ python setup.py bdist_wheel --plat-name manylinux1_x86_64

    - for Windows: `win_amd64`

            $ python setup.py bdist_wheel --plat-name win_amd64

    - for MacOS 10.15: `macosx_10_15_x86_64`

        $ python setup.py bdist_wheel --plat-name macosx_10_15_x86_64


    The distribution is created as a `.whl` file in directory `dist`.

4. Upload a wheel like this:

        $ pip install twine
        $ twine upload dist/*

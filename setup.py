from setuptools import setup

setup(
    name="Terracumber",
    author="Julio González Gil",
    author_email="jgonzalez@suse.com",
    scripts=["terracumber-cli"],
    url="https://github.com/uyuni-project/terracumber",
    description="When Terraform meets Cucumber.",
    long_description=open("README.md").read(),
    # The version of the Jenkins workers where terracumber runs, and of its tests
    python_requires=">=3.11",
    install_requires=[
        "python-hcl2>=7.3.1,!=8.1.0,!=8.1.1,!=8.1.2,<9.0",
        "paramiko",
        "pygit2",
    ],
)

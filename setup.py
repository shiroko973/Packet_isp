from setuptools import setup, find_packages

with open("README.md", "r", encoding="utf-8") as fh:
    long_description = fh.read()

setup(
    name="Packet_isp",
    version="1.0.2",
    author="shiroko",
    author_email="3207774253@qq.com",
    description="package manager - 包管理器",
    long_description=long_description,
    long_description_content_type="text/markdown",
    packages=find_packages(),
    install_requires=[
        "shiroko-netai>=2.5.0",
    ],
    entry_points={
        "console_scripts": [
            "isp = Packet_isp.core:main",
        ],
    },
    classifiers=[
        "Programming Language :: Python :: 3",
        "Operating System :: OS Independent",
    ],
    python_requires=">=3.6",
)

import os
import sys
import argparse
import re
import platform
import subprocess
from pathlib import Path
from typing import Self, Callable, Iterable, Optional, Literal

from colorama import Fore, Back, Style, init as colorama_init
colorama_init(autoreset=True)

FFMPEG_BIN = "ffmpeg"
FFPROBE_BIN = "ffprobe"


class Counters:
  def __init__(self, **counters: int) -> None:
    self.__counters: dict[str, int] = counters
    for key in self.__counters:
      self.__add_method(self.__make_getter(key))
      self.__add_method(self.__make_updater(key))
  
  def total(self) -> int:
    return sum(self.__iter__())

  def __iter__(self) -> Iterable:
    return self.__counters.values()
  
  def __add_method(self, func: Callable) -> None:
    self_func = lambda self, _f=func, *args, **kwargs: _f(self, *args, **kwargs)
    setattr(type(self), func.__name__, self_func)

  def __make_getter(self, key: str) -> Callable:
    def get(self):
      return self.__counters[key]
    get.__name__ = f"get_{key}"
    return get

  def __make_updater(self, key: str) -> Callable:
    def update(self):
      self.__counters[key] += 1
    update.__name__ = f"update_{key}"
    return update
  
  def get(self, counter: str) -> int:
    if counter not in self.__counters:
      raise ValueError(f"no counter of name '{counter}' initialized")
    return self.__counters[counter]

  def update(self, counter: str) -> None:
    if counter not in self.__counters:
      raise ValueError(f"no counter of name '{counter}' initialized")
    self.__counters[counter] += 1


class FFmpeg:
  def __init__(self, *, ffmpeg_bin: str = "ffmpeg", yes: bool = False, colored_echo: bool = False) -> None:
    self.yes: bool = yes
    self.colored_echo: bool = colored_echo
    self.__ffmpeg_bin: str = ffmpeg_bin
    self.__inputs: list[str] = []
    self.__arguments: list[str] = []
    self.__output: list[str] = []
  
  def option(self, key: str, value: Optional[str] = None, *, _type: str = "argument") -> Self:
    match _type:
      case "input":
        _list = self.__inputs
      case "output":
        _list = self.__output
      case "argument":
        _list = self.__arguments
      case _:
        raise TypeError
    _list.append(f"-{key.removeprefix('-')}")
    if value is not None:
      _list.append(value)
    return self
  
  def input(self, file: Path) -> Self:
    return self.option("i", file.resolve(), _type="input")
  
  def output(self, file: Path, options: dict[str, str]) -> Self:
    for key, value in options.items():
      self = self.option(key, value, _type="output")
    self.__output.append(file.resolve())
    return self

  def echo(self, *, sep: Callable[[int, str], str] = lambda i,a: " ") -> str:
    if not self.colored_echo:
      arguments = self.build()
      return "".join([ f"{arg}{sep(i,arg)}" for i,arg in enumerate(arguments[:-1]) ] + [arguments[-1]])
    escape = lambda arg: f"'{str(arg).replace("'", "\\'")}'" if isinstance(arg, Path) else arg
    arguments = []
    reset = Fore.RESET + Back.RESET + Style.RESET_ALL
    arguments.extend([ Style.BRIGHT + arg + reset for arg in (self.__ffmpeg_bin, "-nostdin")])
    arguments.extend([ Fore.CYAN + escape(arg) + reset for arg in self.__inputs ])
    arguments.extend([ Fore.GREEN + str(arg) + reset for arg in self.__arguments ])
    arguments.extend([ Fore.RED + escape(arg) + reset for arg in self.__output ])
    if self.yes:
      arguments.extend([ Style.BRIGHT + "-y" + reset])
    return "".join([ f"{arg}{sep(i,arg)}" for i,arg in enumerate(arguments[:-1]) ] + [arguments[-1]])

  def build(self) -> list[str]:
    arguments = [self.__ffmpeg_bin, "-nostdin"]
    arguments.extend(self.__inputs)
    arguments.extend(self.__arguments)
    arguments.extend(self.__output)
    if self.yes:
      arguments.append("-y")
    return arguments

  def execute(self) -> int:
    command = self.build()
    if platform.system() == "Windows":
      return os.system(" ".join(command))     # subprocess.run refuses to work with ffmpeg on windows
    elif platform.system() == "Linux":
      return subprocess.run(command)
    raise NotImplementedError


def get_stream_info(file: Path, select_streams: Optional[str] = None, show_entries: str = "") -> list[str]:
  cmd = [FFPROBE_BIN, "-v", "error"]
  if select_streams is not None:
    cmd.extend(["-select_streams", select_streams])
  cmd.extend(["-show_entries", f"stream={show_entries}" if show_entries != "" else "stream"])
  cmd.extend(["-of", "default=noprint_wrappers=1:nokey=1", file.resolve()])
  return subprocess.check_output(cmd).decode().strip().split(os.linesep)

def get_codecs(file: Path, streamtype: Optional[Literal["v","a","s"]] = None) -> list[str]:
  return list(filter(lambda c: c!="", get_stream_info(file, streamtype, "codec_name")))

def get_tracks(files: list[Path]) -> dict[Literal["v","a","s"], dict[Path, list[str]]]:
  tracks = { streamtype: {} for streamtype in "vas" }
  for file in files:
    for streamtype in tracks.keys():
      if len(codecs:=get_codecs(file, streamtype)) > 0:
        tracks[streamtype][file] = codecs
  return tracks

def select_video(tracks: dict[Literal["v","a","s"], dict[Path, list[str]]]) -> Optional[Path]:
  for v_file in tracks["v"]:
    if v_file not in tracks["a"]:
      return v_file
  return sorted(tracks["v"])[0] if tracks["v"] else None

# so that the program is idempotent when executed twice and using same out_dir as search_dir
def is_valid_name(file: Path, invalid_prefix: str) -> bool:
  return invalid_prefix not in file.stem

FILE_COMPONENTS = re.compile(r"^((?P<prefix>[^.]*)\.)?((?P<title>[^.]*)\.)?(?P<lang>[a-z]{3})?$")
def extract_language(file: Path) -> Optional[str]:
  if groups := re.match(FILE_COMPONENTS, file.stem):
    return groups["lang"]
  return
def extract_title(file: Path) -> Optional[str]:
  if groups := re.match(FILE_COMPONENTS, file.stem):
    return groups["title"]
  return


def compose_files(*,
  input_files: list[Path] = None,
  search_directory: Path = None,
  output_directory: Path = None,
  out_prefix: str = "",
  verbose: bool = False,
) -> FFmpeg:
  ffmpeg = FFmpeg(ffmpeg_bin=FFMPEG_BIN, yes=True, colored_echo=True)
  counter = Counters(v=0, a=0, s=0)
  
  iter_files = input_files or search_directory.iterdir()
  files = [ file for file in iter_files if file.is_file() ]
  tracks = get_tracks(files)
  tags: dict[str, Optional[str]] = {}

  if verbose:
    print("input files:", files)
    print("found tracks:", tracks)

  video = select_video(tracks)
  if video is not None:
    ffmpeg = (ffmpeg
      .input(video)
      .option("map", f"{counter.total()}:v:0")
    )
    counter.update_v()

    codec_name, height, pix_fmt = get_stream_info(video, "v:0", "codec_name,height,pix_fmt")
    tags[f"{height}{pix_fmt[-1]}"] = None
    tags["vc"] = codec_name

  for streamtype in "as":
    for track, codecs in sorted(tracks[streamtype].items(), key=lambda kv: kv[0]):
      for streamindex, codec in enumerate(codecs):
        ffmpeg = (ffmpeg
          .input(track)
          .option("map", f"{counter.total()}:{streamtype}:{streamindex}")
          .option(f"disposition:{streamtype}:{counter.get(streamtype)}", "-default")
        )
        if language := extract_language(track):
          ffmpeg = ffmpeg.option(f"metadata:s:{streamtype}:{counter.get(streamtype)}", f"language={language}")
        if title := extract_title(track):
          ffmpeg = ffmpeg.option(f"metadata:s:{streamtype}:{counter.get(streamtype)}", f"title={title}")
        counter.update(streamtype)

      tags[f"{streamtype}c"] = f"{tags.get(f"{streamtype}c", "")}-{"-".join(codecs)}"
    codec_names = set(filter(lambda c: c!="", tags.get(f"{streamtype}c", "n").split("-")))
    tags[f"{streamtype}c"] = "-".join(codec_names)

  tags_str = " ".join([ f"[{key}{ "" if value is None else f"-{value}" }]" for key, value in tags.items() ])
  options = { f"c:{streamtype}": "copy" for streamtype in "vas" }
  ffmpeg = ffmpeg.output(output_directory / f"{out_prefix} {tags_str}.mkv", options)
  return ffmpeg


if __name__ == "__main__":
  ap = argparse.ArgumentParser()
  ap_source = ap.add_mutually_exclusive_group(required=True)
  ap_source.add_argument("-s", "--search-dir", type=Path, help="directory where to look for files to compose", required=False)
  ap_source.add_argument("-i", "--input-file", action="append", type=Path, help="one or more files to compose", required=False)
  ap.add_argument("-o", "--output-dir", type=Path, help="output directory for the composed file", required=False)
  ap.add_argument("-p", "--out-prefix", type=str, help="prefix of output filename", required=True)
  ap.add_argument("-y", "--yes", action="store_true", help="execute ffmpeg command without asking", required=False, default=False)
  ap.add_argument("-v", "--verbose", action="store_true", help="more info", required=False, default=False)
  args = ap.parse_args()
  
  out_dir = args.output_dir or args.search_dir
  ffmpeg = compose_files(
    input_files=args.input_file,
    search_directory=args.search_dir,
    output_directory=out_dir,
    out_prefix=args.out_prefix,
    verbose=args.verbose,
  )
  print(ffmpeg.echo(sep=lambda i,a: (" ", " \\\n")[i%2]))
  if args.yes or input("execute? [y|N] ").lower() == "y":
    out_dir.mkdir(parents=True, exist_ok=True)
    ffmpeg.execute()

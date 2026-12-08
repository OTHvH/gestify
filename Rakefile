desc "Run gestify from this checkout (set PYTHON to override the interpreter)"
task :run do
  sh ENV.fetch("PYTHON", ".venv/bin/python"), File.join(__dir__, "src/main.py")
end

desc "Run the rule-based recognizer tests"
task :test do
  sh({ "PYTHONPATH" => File.join(__dir__, "src") },
     ENV.fetch("PYTHON", "python3.11"), "-m", "unittest", "discover", "-s", File.join(__dir__, "tests"))
end

task default: :test

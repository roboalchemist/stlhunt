# Homebrew formula template for stlhunt.
# Copy to Formula/stlhunt.rb in a Homebrew tap. The repository's
# .github/workflows/bump-tap.yml release workflow updates the tag,
# revision, and version lines below (requires the HOMEBREW_TAP_TOKEN
# repository secret). Replace the all-zero revision with the full
# 40-character commit SHA of the release tag before installing.
class Stlhunt < Formula
  desc "CLI for searching, downloading, and visualizing 3D printing files"
  homepage "https://github.com/roboalchemist/stlhunt"
  url "https://github.com/roboalchemist/stlhunt.git",
      tag:      "v0.1.3",
      revision: "0000000000000000000000000000000000000000",
      using:    :git
  version "0.1.3"
  license "MIT"

  depends_on "python@3.11"

  def install
    libexec.install "src", "skill", "README.md", "llms.txt", "docs"

    system Formula["python@3.11"].opt_bin/"pip3.11", "install",
           "--prefer-binary",
           "--target=#{libexec}/vendor",
           "typer>=0.12.0",
           "httpx>=0.27.0",
           "curl_cffi>=0.7.0",
           "rich>=13.0.0",
           "pydantic>=2.0.0",
           "tenacity>=8.0.0",
           "pillow>=10.0.0",
           "trimesh>=4.0.0",
           "pyvista>=0.43.0",
           "anthropic>=0.30.0",
           "tqdm>=4.0.0"

    (bin/"stlhunt").write <<~EOS
      #!/bin/bash
      export PYTHONPATH="#{libexec}/vendor:#{libexec}/src"
      exec "#{Formula["python@3.11"].opt_bin}/python3.11" -c "from stlhunt.main import app; app()" "$@"
    EOS
    chmod 0755, bin/"stlhunt"
  end

  test do
    assert_match "stlhunt", shell_output("#{bin}/stlhunt --help 2>&1")
    assert_match version.to_s, shell_output("#{bin}/stlhunt --version")
    assert_match "stlhunt", shell_output("#{bin}/stlhunt docs")
    assert_match "stlhunt_completion", shell_output("#{bin}/stlhunt completion bash")
  end
end

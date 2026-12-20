import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import ts from "typescript";
import { expect, it } from "vitest";

function sources(directory: string): string[] {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) =>
    entry.isDirectory()
      ? sources(join(directory, entry.name))
      : /\.(tsx?|jsx?)$/.test(entry.name)
        ? [join(directory, entry.name)]
        : [],
  );
}

it("contains no new code comments, explanatory docstrings or TODO blocks", () => {
  const files = [
    ...sources("app"),
    ...sources("tests"),
    ...readdirSync(".").filter((name) => /\.(ts|js)$/.test(name)),
  ];
  for (const file of files) {
    const scanner = ts.createScanner(
      ts.ScriptTarget.Latest,
      false,
      file.endsWith("tsx")
        ? ts.LanguageVariant.JSX
        : ts.LanguageVariant.Standard,
      readFileSync(file, "utf8"),
    );
    for (
      let token = scanner.scan();
      token !== ts.SyntaxKind.EndOfFileToken;
      token = scanner.scan()
    ) {
      expect(
        [
          ts.SyntaxKind.SingleLineCommentTrivia,
          ts.SyntaxKind.MultiLineCommentTrivia,
        ],
        file,
      ).not.toContain(token);
    }
  }
});

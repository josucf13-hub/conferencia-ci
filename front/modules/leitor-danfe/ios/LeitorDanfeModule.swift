import ExpoModulesCore

public final class LeitorDanfeModule: Module {
  public func definition() -> ModuleDefinition {
    Name("LeitorDanfe")

    // `uri`: a foto no aparelho (file://). O texto e a foto não saem daqui; quem vai ao servidor são só as linhas.
    AsyncFunction("lerLinhas") { (uri: String) -> [String: Any] in
      guard let url = URL(string: uri), url.isFileURL else { throw LeitorErro.semImagem }
      return try autoreleasepool { try lerLinhasVision(url: url) }
    }
  }
}

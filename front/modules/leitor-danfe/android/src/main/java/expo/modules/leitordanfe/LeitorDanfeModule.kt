package expo.modules.leitordanfe

import android.net.Uri
import expo.modules.kotlin.Promise
import expo.modules.kotlin.exception.Exceptions
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition

class LeitorDanfeModule : Module() {
  override fun definition() = ModuleDefinition {
    Name("LeitorDanfe")

    // `uri`: a foto no aparelho. O texto e a foto não saem daqui; quem vai ao servidor são só as linhas.
    AsyncFunction("lerLinhas") { uri: String, promise: Promise ->
      val contexto = appContext.reactContext ?: throw Exceptions.ReactContextLost()
      lerLinhasMlKit(contexto, Uri.parse(uri), { promise.resolve(it) }, { promise.reject("ERR_LEITOR_DANFE", it.message, it) })
    }
  }
}

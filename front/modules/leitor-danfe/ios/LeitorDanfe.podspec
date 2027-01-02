Pod::Spec.new do |s|
  s.name           = 'LeitorDanfe'
  s.version        = '1.0.0'
  s.summary        = 'Lê a foto da DANFE no iPhone com o Vision'
  s.description    = 'Devolve as linhas de texto da foto, com os 4 cantos em pixels (#99). Nada sai do aparelho.'
  s.license        = 'UNLICENSED'
  s.author         = 'Rota Fácil'
  s.homepage       = 'https://example.invalid'
  s.platforms      = { :ios => '16.4' }
  s.source         = { git: '' }
  s.static_framework = true

  s.dependency 'ExpoModulesCore'

  s.source_files = '**/*.{h,m,swift}'
  s.pod_target_xcconfig = {
    'DEFINES_MODULE' => 'YES',
    'SWIFT_COMPILATION_MODE' => 'wholemodule'
  }
end

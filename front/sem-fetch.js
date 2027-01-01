// O expo-task-manager põe `fetch` nos modos de segundo plano do iPhone, e o app não usa: a Apple recusa modo sem uso
// (regra 2.5.4). Sobra só `location`, no app do Frete (#103).
const { withInfoPlist } = require('expo/config-plugins');

module.exports = (config) =>
  withInfoPlist(config, (c) => {
    c.modResults.UIBackgroundModes = (c.modResults.UIBackgroundModes ?? []).filter((modo) => modo !== 'fetch');
    return c;
  });

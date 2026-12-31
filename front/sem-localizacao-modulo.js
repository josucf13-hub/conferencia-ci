// No lugar de expo-location e expo-task-manager no app da Nota (metro.config.js): o JavaScript que os importa não muda,
// mas nada é chamado, porque a localização do Nota é desligada (TEM falso em src/localizacao.native.ts).
module.exports = {};

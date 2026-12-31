// A entrada do app. A tarefa da localização (#103) precisa existir assim que o código carrega: o Android abre o app sem
// tela nenhuma para entregar um ponto, e o _layout do expo-router só roda quando há tela.
import 'expo-router/entry';
import './src/localizacao';

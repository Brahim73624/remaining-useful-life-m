import time
import math
import statistics
import struct
import smbus
import joblib
import numpy as np
import json
import os
import threading
import logging
from collections import deque
from flask import Flask, jsonify

from gpiozero import LED, Buzzer
from luma.core.interface.serial import i2c
from luma.oled.device import ssd1306
from PIL import Image, ImageDraw
from rul import RULEstimator


# =====================================
# 1. MODELE IA (ETAT DU MOTEUR)
# =====================================

modele = joblib.load("modele_moteur.pkl")
CLASSES = [int(c) for c in getattr(modele, "classes_", [0, 1, 2])]


# =====================================
# 2. MPU6050
# =====================================

ADDR = 0x68
bus = smbus.SMBus(1)

bus.write_byte_data(ADDR, 0x6B, 0x00)
time.sleep(0.1)

bus.write_byte_data(ADDR, 0x1A, 0x01)
bus.write_byte_data(ADDR, 0x19, 0x01)
bus.write_byte_data(ADDR, 0x1C, 0x08)
bus.write_byte_data(ADDR, 0x1B, 0x08)

ACC = 8192.0 / 9.81
GYR = 65.5


# =====================================
# 3. LED ET BUZZER
# =====================================

led_verte = LED(17)
led_rouge = LED(27)
buzzer = Buzzer(22)

led_verte.off()
led_rouge.off()
buzzer.off()

# Acquittement : coupe le buzzer pendant ce nombre de secondes
# (doit correspondre a SILENCE_MS dans la page web : 60000 ms)
DUREE_SILENCE = 60
silence_jusqu = 0.0


# =====================================
# 4. ECRAN OLED
# =====================================

serial = i2c(port=1, address=0x3C)
device = ssd1306(serial)


def afficher(ligne1, ligne2="", ligne3=""):
    image = Image.new("1", device.size)
    dessin = ImageDraw.Draw(image)
    dessin.text((0, 5), ligne1, fill=255)
    dessin.text((0, 25), ligne2, fill=255)
    dessin.text((0, 45), ligne3, fill=255)
    device.display(image)


# =====================================
# 5. LECTURE DU MPU6050
# =====================================

def lire_capteur():
    raw = bus.read_i2c_block_data(ADDR, 0x3B, 14)
    valeurs = struct.unpack(">hhhhhhh", bytes(raw))

    ax = valeurs[0] / ACC
    ay = valeurs[1] / ACC
    az = valeurs[2] / ACC

    gx = valeurs[4] / GYR
    gy = valeurs[5] / GYR
    gz = valeurs[6] / GYR

    return [ax, ay, az], [gx, gy, gz]


# =====================================
# 6. CARACTERISTIQUES
# =====================================

def calculer_features(accelerations, gyroscopes):
    """Features du modele d'etat (inchange)."""
    moy_acc = [statistics.mean(x[i] for x in accelerations) for i in range(3)]
    moy_gyr = [statistics.mean(x[i] for x in gyroscopes) for i in range(3)]

    norme_acc = [
        math.sqrt(sum((x[i] - moy_acc[i]) ** 2 for i in range(3)))
        for x in accelerations
    ]
    norme_gyr = [
        math.sqrt(sum((x[i] - moy_gyr[i]) ** 2 for i in range(3)))
        for x in gyroscopes
    ]

    return statistics.stdev(norme_acc), statistics.stdev(norme_gyr)


def features_vibration(accelerations):
    """Features du modele RUL : rms, kurtosis, crest, peak-to-peak."""
    normes = [math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2) for a in accelerations]
    m = statistics.mean(normes)
    x = [v - m for v in normes]          # on retire la gravite

    rms = math.sqrt(sum(v * v for v in x) / len(x))
    if rms < 1e-9:
        return None

    kurt = (sum(v ** 4 for v in x) / len(x)) / (rms ** 4) - 3.0
    crest = max(abs(v) for v in x) / rms
    p2p = max(x) - min(x)

    return [rms, kurt, crest, p2p]


# =====================================
# 7. GESTION DES ETATS
# =====================================

def gerer_etat(classe, probabilites, rul_texte=""):
    led_verte.off()
    led_rouge.off()
    buzzer.off()

    if classe == 0:
        afficher("MOTEUR ARRETE", "Surveillance active", "Classe : 0")
        print("Etat : MOTEUR ARRETE")

    elif classe == 1:
        led_verte.on()
        afficher("MOTEUR NORMAL", "Fonctionnement OK", rul_texte or "Classe : 1")
        print("Etat : FONCTIONNEMENT NORMAL")

    elif classe == 2:
        led_rouge.on()
        # Le buzzer reste coupe tant que l'alarme est acquittee depuis le telephone
        if time.time() >= silence_jusqu:
            buzzer.on()
        afficher("ALERTE !", "VIBRATION ANORMALE", rul_texte or "Classe : 2")
        print("Etat : FONCTIONNEMENT ANORMAL")

    print("Probabilites :", probabilites)
    print("--------------------------------")



# =====================================
# 7b. SERVEUR WEB (application mobile)
# =====================================

PAGE = r"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#11151a" id="themecolor">
<title>Surveillance moteur</title>
<style>
:root{
  --bg:#11151a; --panel:#1a2027; --line:#2a323b; --txt:#e9e7e0; --dim:#8b96a1;
  --ok:#35d07f; --warn:#ffc400; --bad:#ff3b30; --idle:#5d6975;
  --f:"Bahnschrift","DIN Alternate","Roboto Condensed","Arial Narrow",system-ui,sans-serif;
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
[hidden]{display:none!important}
html,body{margin:0;background:var(--bg);color:var(--txt);font-family:var(--f)}
body{min-height:100vh;padding:max(14px,env(safe-area-inset-top)) 14px max(24px,env(safe-area-inset-bottom))}
button{font-family:var(--f);color:inherit;cursor:pointer}
button:focus-visible{outline:3px solid var(--warn);outline-offset:3px}
#app{max-width:520px;margin:0 auto}
b,.num{font-variant-numeric:tabular-nums}

/* --- en-tete --- */
header{display:flex;align-items:center;justify-content:space-between;margin-bottom:14px}
header h1{margin:0;font-size:19px;font-weight:600;letter-spacing:.2px}
.right{display:flex;align-items:center;gap:8px;color:var(--dim);font-size:14px}
.dot{width:10px;height:10px;border-radius:50%;background:var(--idle)}
.dot.on{background:var(--ok)} .dot.off{background:var(--bad);animation:blink 1s infinite}
#offline{background:#3a1512;border:1px solid var(--bad);color:#ffb4ad;padding:10px 12px;border-radius:8px;margin-bottom:12px;font-size:14px}

/* --- instrument principal --- */
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:16px 14px 14px;text-align:center;position:relative;overflow:hidden}
.panel::after{content:"";position:absolute;left:0;top:0;bottom:0;width:5px;background:var(--idle);transition:background .4s}
body[data-s="normal"] .panel::after{background:var(--ok)}
body[data-s="anormal"] .panel::after{background:var(--bad)}
#pill{font-size:20px;font-weight:600;margin-bottom:6px}
body[data-s="normal"] #pill{color:var(--ok)} body[data-s="anormal"] #pill{color:var(--bad)}
#gauge{width:100%;max-width:380px;height:auto;display:block;margin:0 auto}
#gauge .z{fill:none;stroke-width:14}
#gauge .z.ok{stroke:#1f7a4a} #gauge .z.warn{stroke:#a07f00} #gauge .z.bad{stroke:#9b231c}
body[data-s="normal"] #gauge .z.ok{stroke:var(--ok)}
body[data-s="anormal"] #gauge .z.bad{stroke:var(--bad)}
body[data-s="anormal"] #gauge .z.warn{stroke:var(--warn)}
#gauge .tk{stroke:var(--dim);stroke-width:2}
#gauge .tl{fill:var(--dim);font-size:12px;font-family:var(--f)}
#needle{transform-origin:150px 150px;transition:transform .9s cubic-bezier(.3,1.5,.5,1);transform:rotate(0deg)}
#needle line{stroke:var(--txt);stroke-width:4;stroke-linecap:round}
#needle circle{fill:var(--txt)}
.big{margin-top:-6px;line-height:1.05}
.big b{display:block;font-size:46px;font-weight:700}
.big span{color:var(--dim);font-size:14px}

.strip{display:grid;grid-template-columns:repeat(3,1fr);margin-top:12px;border:1px solid var(--line);border-radius:10px;background:var(--panel)}
.strip div{padding:12px 6px;text-align:center;border-right:1px solid var(--line)}
.strip div:last-child{border-right:0}
.strip b{display:block;font-size:22px;font-weight:600}
.strip span{color:var(--dim);font-size:12px}

/* --- duree de vie restante --- */
.rul{margin-top:12px;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px}
.rul .hd{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:10px}
.rul .hd span{color:var(--dim);font-size:14px} .rul .hd b{font-size:26px}
#rulbar{display:grid;grid-template-columns:repeat(12,1fr);gap:4px;height:26px}
#rulbar i{background:#242c35;border-radius:3px}
#rulbar i.f.ok{background:var(--ok)} #rulbar i.f.warn{background:var(--warn)} #rulbar i.f.bad{background:var(--bad)}
#rulbar.calib i{animation:shimmer 1.4s infinite} #rulbar.calib i:nth-child(2n){animation-delay:.2s}
.rul small{display:block;margin-top:8px;color:var(--dim);font-size:12px}

/* --- tendance --- */
.trend{margin-top:12px;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 12px 10px}
.trend .hd{display:flex;justify-content:space-between;color:var(--dim);font-size:13px;margin-bottom:6px}
#graph{width:100%;height:150px;display:block}
#timeline{display:flex;gap:2px;height:12px;margin-top:8px}
#timeline i{flex:1;border-radius:2px;background:var(--idle)}
#timeline i.t1{background:var(--ok)} #timeline i.t2{background:var(--bad)}
.probs{margin-top:12px;background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px 14px}
.probs .row{display:grid;grid-template-columns:76px 1fr 46px;align-items:center;gap:8px;font-size:14px;margin:6px 0}
.probs .bar{height:8px;background:#242c35;border-radius:4px;overflow:hidden}
.probs .bar i{display:block;height:100%;width:0;transition:width .5s;border-radius:4px}
.probs .row span:last-child{text-align:right;color:var(--dim)}
#log{list-style:none;margin:12px 0 0;padding:0;font-size:14px}
#log li{padding:8px 2px;border-top:1px solid var(--line);display:flex;gap:10px}
#log li time{color:var(--dim);min-width:62px}
#log li.t2{color:#ff8a82} #log li.t1{color:#7fe0ab}
.actions{display:grid;gap:10px;margin-top:14px}
.btn{padding:14px;border-radius:10px;border:1px solid var(--line);background:var(--panel);font-size:16px;font-weight:600}
.btn.need{border-color:var(--warn);color:var(--warn);animation:glow 1.6s infinite}
.btn.ghost{color:var(--dim);font-weight:500;font-size:14px}

/* --- bandeau quand l'alerte est reduite --- */
#banner{position:fixed;left:0;right:0;top:0;z-index:40;border:0;padding:max(12px,env(safe-area-inset-top)) 14px 12px;
  background:var(--bad);color:#fff;font-weight:700;font-size:17px;text-align:center;animation:blink 1.2s infinite}
#banner.muted{background:#8a6a00;animation:none}

/* --- PRISE DE CONTROLE PAR L'ALARME --- */
#alarm{position:fixed;inset:0;z-index:50;display:flex;align-items:center;justify-content:center;text-align:center;
  padding:60px 22px;overflow:hidden;
  background:radial-gradient(circle at 50% 38%,#7f1411 0%,#43090a 55%,#190405 100%)}
#alarm.hidden{display:none}
#alarm::before{content:"";position:absolute;inset:0;background:#ff2a1f;opacity:0;pointer-events:none;animation:flash 1s infinite}
body.lvl2 #alarm::before{animation-duration:.7s}
body.lvl3 #alarm::before{animation-duration:.5s}
.stripe{position:absolute;left:0;right:0;height:28px;
  background:repeating-linear-gradient(-45deg,#ffc400 0 18px,#14090a 18px 36px);background-size:51px 51px;
  animation:slide 1s linear infinite}
.stripe.top{top:0} .stripe.bot{bottom:0;animation-direction:reverse}
body.lvl2 .stripe{animation-duration:.6s} body.lvl3 .stripe{animation-duration:.3s}
.triwrap{position:relative;width:104px;height:94px;margin:0 auto}
.ripples{position:absolute;left:50%;top:50%;width:0;height:0}
.ripples i{position:absolute;left:-110px;top:-110px;width:220px;height:220px;border-radius:50%;
  border:3px solid rgba(255,196,0,.7);opacity:0;animation:ripple 2.4s infinite}
.ripples i:nth-child(2){animation-delay:.8s} .ripples i:nth-child(3){animation-delay:1.6s}
body.lvl3 .ripples i{animation-duration:1.2s}
.core{position:relative;width:100%;max-width:420px}
body.lvl3 #alarm:not(.muted) .core{animation:shake .5s infinite}
.tri{position:relative;width:104px;height:94px;animation:pulse 1s infinite}
#alvl{margin:10px 0 0;font-size:54px;line-height:1;font-weight:800;letter-spacing:1px}
#asub{margin:8px 0 0;font-size:20px;color:#ffd9d6}
#atime{margin:14px 0 2px;font-size:64px;font-weight:700;font-variant-numeric:tabular-nums}
#aratio{margin:0 0 6px;font-size:20px;color:#ffc400;font-weight:600}
#alock{margin:8px 0;color:#fff;background:rgba(0,0,0,.45);padding:8px 10px;border-radius:8px;font-size:15px}
#hold{position:relative;width:150px;height:150px;margin:14px auto 6px;display:block;border:0;border-radius:50%;
  background:rgba(0,0,0,.35);touch-action:none;user-select:none;-webkit-user-select:none;-webkit-touch-callout:none}
#hold svg{position:absolute;inset:0;width:100%;height:100%;transform:rotate(-90deg)}
#hold .ht{fill:none;stroke:rgba(255,255,255,.22);stroke-width:8}
#hold #hp{fill:none;stroke:#fff;stroke-width:8;stroke-linecap:round;stroke-dasharray:414.7;stroke-dashoffset:414.7}
#hold span{position:relative;font-size:16px;font-weight:700;line-height:1.2;padding:0 22px;display:block}
#hold.pressing{background:rgba(255,255,255,.12)}
#amute{margin:16px 0 8px;font-size:19px;color:#ffe08a}
#alarm.muted{background:radial-gradient(circle at 50% 38%,#4d3b00 0%,#241b00 60%,#120d00 100%)}
#alarm.muted::before{animation:none}
#alarm.muted .stripe{animation-play-state:paused;opacity:.45}
#alarm.muted .ripples i{animation:none;opacity:0}
#alarm.muted .tri{animation:none}
.link{background:none;border:0;color:#fff;text-decoration:underline;font-size:16px;padding:12px;opacity:.85}

@keyframes blink{50%{opacity:.45}}
@keyframes shimmer{50%{opacity:.35}}
@keyframes glow{50%{box-shadow:0 0 0 4px rgba(255,196,0,.25)}}
@keyframes flash{0%,100%{opacity:0}50%{opacity:.30}}
@keyframes slide{to{background-position:51px 0}}
@keyframes ripple{0%{transform:scale(.35);opacity:.8}100%{transform:scale(2.6);opacity:0}}
@keyframes pulse{50%{transform:scale(1.08)}}
@keyframes shake{0%,100%{transform:translateX(0)}25%{transform:translateX(-4px)}75%{transform:translateX(4px)}}
@media (prefers-reduced-motion:reduce){
  #alarm::before,.stripe,.ripples i,.tri,.core,#banner,.btn.need,.dot.off{animation:none!important}
  #needle{transition:none}
}
</style></head>
<body data-s="init">
<div id="app">
  <header>
    <h1>Surveillance moteur</h1>
    <div class="right"><span id="clock" class="num"></span><span id="conn" class="dot"></span></div>
  </header>
  <div id="offline" hidden>Connexion perdue avec le Raspberry Pi. Vérifie le Wi-Fi et que le programme tourne.</div>

  <section class="panel">
    <div id="pill">Connexion...</div>
    <svg id="gauge" viewBox="0 0 300 168" role="img" aria-label="Vibration par rapport à la normale">
      <g id="zones"></g>
      <g id="needle"><line x1="150" y1="150" x2="50" y2="150"/><circle cx="150" cy="150" r="9"/></g>
    </svg>
    <div class="big"><b id="ratio">--</b><span id="ratiocap">calibrage de la vibration normale</span></div>
  </section>

  <section class="strip">
    <div><b id="vib" class="num">--</b><span>Vibration (m/s²)</span></div>
    <div><b id="basev" class="num">--</b><span>Normale (m/s²)</span></div>
    <div><b id="dur" class="num">--</b><span>Dans cet état</span></div>
  </section>

  <section class="rul">
    <div class="hd"><span>Durée de vie restante</span><b id="rulv">--</b></div>
    <div id="rulbar" class="calib"></div>
    <small>Estimation indicative, modèle entraîné sur le jeu de données IMS</small>
  </section>

  <section class="trend">
    <div class="hd"><span>Vibration</span><span id="trendmax"></span></div>
    <canvas id="graph"></canvas>
    <div id="timeline" title="Etat des dernières mesures"></div>
  </section>

  <section class="probs">
    <div class="row"><span>Arrêt</span><div class="bar"><i id="pb0" style="background:var(--idle)"></i></div><span id="pv0">--</span></div>
    <div class="row"><span>Normal</span><div class="bar"><i id="pb1" style="background:var(--ok)"></i></div><span id="pv1">--</span></div>
    <div class="row"><span>Anormal</span><div class="bar"><i id="pb2" style="background:var(--bad)"></i></div><span id="pv2">--</span></div>
  </section>

  <ul id="log"></ul>

  <div class="actions">
    <button id="son" class="btn need" type="button">Activer l'alarme sonore</button>
    <button id="test" class="btn ghost" type="button">Tester l'alerte pendant 12 secondes</button>
  </div>
</div>

<button id="banner" type="button" hidden></button>

<div id="alarm" class="hidden" role="alertdialog" aria-live="assertive" aria-label="Alerte moteur">
  <div class="stripe top"></div><div class="stripe bot"></div>
  <div class="core">
    <div class="triwrap"><div class="ripples"><i></i><i></i><i></i></div>
    <svg class="tri" viewBox="0 0 100 90" aria-hidden="true">
      <path d="M50 6 L95 84 H5 Z" fill="#ffc400" stroke="#190405" stroke-width="5" stroke-linejoin="round"/>
      <rect x="45" y="30" width="10" height="30" rx="3" fill="#190405"/><circle cx="50" cy="71" r="6" fill="#190405"/>
    </svg></div>
    <h2 id="alvl">Attention</h2>
    <p id="asub">Vibration anormale détectée</p>
    <div id="atime">00:00</div>
    <p id="aratio"></p>
    <p id="alock" hidden>Le son est bloqué par le navigateur. Touche l'écran pour l'activer.</p>
    <button id="hold" type="button">
      <svg viewBox="0 0 150 150" aria-hidden="true"><circle class="ht" cx="75" cy="75" r="66"/><circle id="hp" cx="75" cy="75" r="66"/></svg>
      <span>Maintenir pour couper l'alarme</span>
    </button>
    <p id="amute" hidden>Alarme coupée. Elle revient dans <b id="acd">60</b> s si l'anomalie continue.</p>
    <button id="mini" class="link" type="button">Voir le tableau de bord</button>
  </div>
</div>

<script>
(function(){
"use strict";
var $=function(id){return document.getElementById(id);};
var MAXR=5, SEG=12, CAP_H=72, CIRC=414.7, SILENCE_MS=60000, HOLD_MS=1200;
var FAKE={etat_classe:"normal",vibration:0,alerte:false,historique:[],etats:[],rul_texte:"--",rul_h:null,silence_restant:0};
var LABEL={arret:"Moteur à l'arrêt",normal:"Fonctionnement normal",anormal:"Vibration anormale"};
var CODE={arret:0,normal:1,anormal:2};

/* ---------- etat ---------- */
var AC=null, master=null, osc1=null, osc2=null, lfo=null, lfoG=null, vibTimer=null;
var sirenOn=false, soundMuted=false, unlocked=false, firstClick=true, soundStart=0;
var isAlert=false, alertStart=0, calm=0, dismissed=false, wasMuted=false;
var silenceUntil=0, lastAck=0, testUntil=0;
var lastOk=0, prevClass=null, stateSince=Date.now(), last=null, wl=null, titleTimer=null;
var normVib=[], events=[], ratioNow=0, vibNow=0;

/* ---------- jauge ---------- */
function pol(r,deg){var t=deg*Math.PI/180;return [150+r*Math.cos(t),150-r*Math.sin(t)];}
function arcPath(r,v0,v1){
  var p0=pol(r,180-v0/MAXR*180), p1=pol(r,180-v1/MAXR*180);
  return "M"+p0[0].toFixed(1)+" "+p0[1].toFixed(1)+" A"+r+" "+r+" 0 0 1 "+p1[0].toFixed(1)+" "+p1[1].toFixed(1);
}
(function(){
  var s="";
  [[0,1.5,"ok"],[1.5,3,"warn"],[3,5,"bad"]].forEach(function(z){
    s+='<path class="z '+z[2]+'" d="'+arcPath(112,z[0],z[1])+'"/>';
  });
  for(var i=0;i<=MAXR;i++){
    var a=180-i/MAXR*180, p1=pol(95,a), p2=pol(103,a), p3=pol(131,a);
    s+='<line class="tk" x1="'+p1[0].toFixed(1)+'" y1="'+p1[1].toFixed(1)+'" x2="'+p2[0].toFixed(1)+'" y2="'+p2[1].toFixed(1)+'"/>';
    s+='<text class="tl" x="'+p3[0].toFixed(1)+'" y="'+(p3[1]+4).toFixed(1)+'" text-anchor="middle">'+i+'×</text>';
  }
  $("zones").innerHTML=s;
  var b=""; for(var k=0;k<SEG;k++){b+="<i></i>";} $("rulbar").innerHTML=b;
})();

/* ---------- outils ---------- */
function median(a){var b=a.slice().sort(function(x,y){return x-y;}),n=b.length;return n?(n%2?b[(n-1)/2]:(b[n/2-1]+b[n/2])/2):0;}
function pad(n){return n<10?"0"+n:""+n;}
function mmss(ms){var s=Math.max(0,Math.floor(ms/1000));return pad(Math.floor(s/60))+":"+pad(s%60);}
function fr(x,d){return x.toFixed(d).replace(".",",");}
function hhmmss(){return new Date().toLocaleTimeString("fr-FR");}

/* ---------- sirene ---------- */
function unlock(){
  if(unlocked&&AC&&AC.state==="running") return;
  try{
    AC=AC||new (window.AudioContext||window.webkitAudioContext)();
    AC.resume().then(function(){unlocked=(AC.state==="running");updateSoundBtn();});
    var o=AC.createOscillator(),g=AC.createGain(); g.gain.value=0; o.connect(g); g.connect(AC.destination); o.start(); o.stop(AC.currentTime+.05);
  }catch(e){}
  wake();
}
function beep(){
  if(!AC||AC.state!=="running") return;
  var o=AC.createOscillator(),g=AC.createGain(),t=AC.currentTime;
  o.frequency.value=880; g.gain.value=.0001; g.gain.exponentialRampToValueAtTime(.2,t+.02); g.gain.exponentialRampToValueAtTime(.0001,t+.3);
  o.connect(g); g.connect(AC.destination); o.start(); o.stop(t+.32);
}
function startSiren(){
  if(!AC||sirenOn||AC.state!=="running") return;
  master=AC.createGain(); master.gain.value=0;
  var filt=AC.createBiquadFilter(); filt.type="lowpass"; filt.frequency.value=3200;
  osc1=AC.createOscillator(); osc1.type="sawtooth"; osc1.frequency.value=750;
  osc2=AC.createOscillator(); osc2.type="square"; osc2.frequency.value=750; osc2.detune.value=9;
  var g2=AC.createGain(); g2.gain.value=.35;
  lfo=AC.createOscillator(); lfo.type="triangle"; lfo.frequency.value=.7;
  lfoG=AC.createGain(); lfoG.gain.value=240;
  lfo.connect(lfoG); lfoG.connect(osc1.frequency); lfoG.connect(osc2.frequency);
  osc1.connect(filt); osc2.connect(g2); g2.connect(filt); filt.connect(master); master.connect(AC.destination);
  osc1.start(); osc2.start(); lfo.start();
  sirenOn=true; soundStart=Date.now();
  var pat=[350,120,350,120,700];
  if(navigator.vibrate) navigator.vibrate(pat);
  vibTimer=setInterval(function(){if(navigator.vibrate) navigator.vibrate(pat);},1900);
}
function stopSiren(){
  if(!sirenOn) return; sirenOn=false;
  clearInterval(vibTimer); vibTimer=null; if(navigator.vibrate) navigator.vibrate(0);
  var m=master, nodes=[osc1,osc2,lfo];
  try{m.gain.setTargetAtTime(0,AC.currentTime,.05);}catch(e){}
  setTimeout(function(){nodes.forEach(function(n){try{n.stop();}catch(e){}});try{m.disconnect();}catch(e){}},400);
}
function sirenUpdate(el){
  if(!sirenOn) return;
  var lvl=el<8000?1:(el<25000?2:3), t=AC.currentTime;
  var base=[0,750,860,980][lvl], rate=[0,.7,1.3,2.3][lvl], dev=[0,240,300,380][lvl];
  var vol=Math.min(1,.25+(Date.now()-soundStart)/15000*.75)*.6;   /* volume progressif */
  master.gain.setTargetAtTime(vol,t,.15);
  osc1.frequency.setTargetAtTime(base,t,.2); osc2.frequency.setTargetAtTime(base,t,.2);
  lfo.frequency.setTargetAtTime(rate,t,.2); lfoG.gain.setTargetAtTime(dev,t,.2);
}
function wake(){
  try{ if("wakeLock" in navigator && !wl){ navigator.wakeLock.request("screen").then(function(l){wl=l;l.addEventListener("release",function(){wl=null;});}).catch(function(){}); } }catch(e){}
}
function updateSoundBtn(){
  var b=$("son");
  if(!unlocked){b.textContent="Activer l'alarme sonore";b.className="btn need";}
  else if(soundMuted){b.textContent="Alarme sonore coupée. Toucher pour réactiver";b.className="btn";}
  else{b.textContent="Alarme sonore activée";b.className="btn";}
}

/* ---------- cycle d'une alerte ---------- */
function startAlert(){
  isAlert=true; alertStart=Date.now(); dismissed=false; wasMuted=false;
  $("themecolor").setAttribute("content","#7f1411");
  var on=true; clearInterval(titleTimer);
  titleTimer=setInterval(function(){document.title=on?"ALERTE moteur":"Surveillance moteur";on=!on;},900);
}
function endAlert(){
  isAlert=false; stopSiren(); clearInterval(titleTimer); titleTimer=null;
  document.title="Surveillance moteur"; $("themecolor").setAttribute("content","#11151a");
  document.body.classList.remove("lvl1","lvl2","lvl3");
  $("alarm").classList.add("hidden"); $("banner").hidden=true;
}
function ack(){
  lastAck=Date.now(); silenceUntil=Date.now()+SILENCE_MS;
  if(Date.now()<testUntil) return;
  try{fetch("/api/ack",{method:"POST"}).catch(function(){});}catch(e){}
}

/* ---------- affichage ---------- */
function logEvent(txt,c){events.unshift({t:hhmmss(),txt:txt,c:c}); if(events.length>6) events.pop();
  $("log").innerHTML=events.map(function(e){return '<li class="t'+e.c+'"><time>'+e.t+'</time><span>'+e.txt+'</span></li>';}).join("");}

function draw(h,base,col){
  var c=$("graph"), dpr=window.devicePixelRatio||1, w=c.clientWidth, hh=c.clientHeight;
  if(c.width!==Math.round(w*dpr)){c.width=Math.round(w*dpr);c.height=Math.round(hh*dpr);}
  var g=c.getContext("2d"); g.setTransform(dpr,0,0,dpr,0,0); g.clearRect(0,0,w,hh);
  if(!h||h.length<2) return;
  var max=Math.max.apply(null,h.concat([base*1.5,.5]))*1.15;
  function X(i){return i*(w/(h.length-1));} function Y(v){return hh-6-(v/max)*(hh-14);}
  g.strokeStyle="#2a323b"; g.lineWidth=1; g.setLineDash([]);
  for(var i=1;i<4;i++){g.beginPath();g.moveTo(0,hh*i/4);g.lineTo(w,hh*i/4);g.stroke();}
  if(base>0){g.setLineDash([5,5]);g.strokeStyle="rgba(53,208,127,.8)";g.beginPath();g.moveTo(0,Y(base));g.lineTo(w,Y(base));g.stroke();
    g.setLineDash([]);g.fillStyle="rgba(53,208,127,.9)";g.font="12px sans-serif";g.fillText("normale",6,Y(base)-5);}
  var gr=g.createLinearGradient(0,0,0,hh); gr.addColorStop(0,col+"66"); gr.addColorStop(1,col+"00");
  g.beginPath(); g.moveTo(X(0),hh); h.forEach(function(v,i){g.lineTo(X(i),Y(v));}); g.lineTo(X(h.length-1),hh); g.closePath(); g.fillStyle=gr; g.fill();
  g.beginPath(); h.forEach(function(v,i){i?g.lineTo(X(i),Y(v)):g.moveTo(X(i),Y(v));});
  g.strokeStyle=col; g.lineWidth=3; g.lineJoin="round"; g.stroke();
  g.beginPath(); g.arc(X(h.length-1),Y(h[h.length-1]),5,0,6.3); g.fillStyle=col; g.fill();
  $("trendmax").textContent="max "+fr(max,1)+" m/s²";
}

function render(d){
  last=d;
  var test=Date.now()<testUntil;
  var cls=d.etat_classe||"arret", vib=d.vibration||0, alerte=!!d.alerte;
  if(cls==="normal"&&vib>0){normVib.push(vib); if(normVib.length>240) normVib.shift();}
  var base=normVib.length>=5?median(normVib):0;
  var ratio=base>0?vib/base:0;

  if(prevClass!==cls){
    if(prevClass!==null&&!test){
      logEvent(cls==="anormal"?"Alerte déclenchée":(cls==="normal"?"Fonctionnement normal":"Moteur à l'arrêt"),CODE[cls]);
    }
    prevClass=cls; stateSince=Date.now();
  }
  if(test){cls="anormal"; alerte=true; ratio=3.4;}
  ratioNow=ratio; vibNow=vib;
  document.body.setAttribute("data-s",cls);
  $("pill").textContent=LABEL[cls]||cls;

  $("needle").style.transform="rotate("+(Math.min(ratio,MAXR*1.04)/MAXR*180).toFixed(1)+"deg)";
  $("ratio").textContent=ratio>0?fr(ratio,1)+"×":"--";
  $("ratiocap").textContent=ratio>0?"la vibration normale":(base>0?"moteur à l'arrêt":"calibrage de la vibration normale");
  $("vib").textContent=fr(vib,2); $("basev").textContent=base>0?fr(base,2):"--";

  var bar=$("rulbar"), kids=bar.children, rh=d.rul_h;
  if(rh===null||rh===undefined){
    var stop=(cls==="arret");
    bar.className=stop?"":"calib"; for(var i=0;i<SEG;i++) kids[i].className="";
    $("rulv").textContent=stop?"--":"calibrage";
  }else{
    bar.className=""; var n=Math.max(0,Math.min(SEG,Math.ceil(rh/(CAP_H/SEG)))), tone=rh>36?"ok":(rh>18?"warn":"bad");
    for(var j=0;j<SEG;j++) kids[j].className=j<n?"f "+tone:"";
    $("rulv").textContent=d.rul_texte||"--";
  }

  var col=cls==="anormal"?"#ff3b30":(cls==="normal"?"#35d07f":"#8b96a1");
  draw(d.historique||[],base,col);
  $("timeline").innerHTML=(d.etats||[]).map(function(c){return '<i class="t'+c+'"></i>';}).join("");
  var cl=d.classes||[0,1,2];
  (d.probas||[]).forEach(function(p,i){var k=cl[i],b=$("pb"+k); if(b){b.style.width=(p*100).toFixed(0)+"%"; $("pv"+k).textContent=(p*100).toFixed(0)+" %";}});

  if(!test&&Date.now()-lastAck>3000) silenceUntil=Date.now()+(d.silence_restant||0)*1000;
  if(alerte){calm=0; if(!isAlert) startAlert();}
  else if(isAlert){calm++; if(calm>=2) endAlert();}
}

function poll(){
  fetch("/api/data",{cache:"no-store"}).then(function(r){return r.json();}).then(function(d){lastOk=Date.now(); render(d);}).catch(function(){});
}

function tick(){
  var now=Date.now();
  $("clock").textContent=new Date().toLocaleTimeString("fr-FR",{hour:"2-digit",minute:"2-digit"});
  var off=lastOk>0?(now-lastOk>4000):(now-bootTime>4000);
  $("conn").className="dot "+(off?"off":"on"); $("offline").hidden=!off;
  if(prevClass!==null) $("dur").textContent=mmss(now-stateSince);
  if(!isAlert) return;

  var el=now-alertStart, lvl=el<8000?1:(el<25000?2:3), muted=now<silenceUntil;
  var b=document.body; b.classList.remove("lvl1","lvl2","lvl3"); b.classList.add("lvl"+lvl);
  if(wasMuted&&!muted) dismissed=false;
  wasMuted=muted;

  var al=$("alarm"); al.classList.toggle("hidden",dismissed); al.classList.toggle("muted",muted);
  var bn=$("banner"); bn.hidden=!dismissed; bn.className=muted?"muted":"";
  bn.textContent=(muted?"Alarme coupée":"ALERTE en cours")+"  "+mmss(el)+"  Toucher pour ouvrir";

  $("alvl").textContent=["","Attention","Danger","Critique"][lvl];
  $("asub").textContent=["","Vibration anormale détectée","L'anomalie persiste","Intervention immédiate requise"][lvl];
  $("atime").textContent=mmss(el);
  $("aratio").textContent=ratioNow>0?fr(ratioNow,1)+"× la vibration normale":"Vibration "+fr(vibNow,2)+" m/s²";
  $("hold").hidden=muted; $("amute").hidden=!muted; $("acd").textContent=Math.max(0,Math.ceil((silenceUntil-now)/1000));
  $("alock").hidden=unlocked;

  if(!muted&&unlocked&&!soundMuted){ if(!sirenOn) startSiren(); sirenUpdate(el); }
  else if(sirenOn){ stopSiren(); }
}

/* ---------- maintien pour couper ---------- */
var holdT=0, holdRaf=0, hp=$("hp"), hold=$("hold");
function holdReset(){cancelAnimationFrame(holdRaf);hold.classList.remove("pressing");hp.style.strokeDashoffset=CIRC;}
function holdLoop(){
  var p=Math.min(1,(performance.now()-holdT)/HOLD_MS);
  hp.style.strokeDashoffset=(CIRC*(1-p)).toFixed(1);
  if(p>=1){holdReset();ack();return;}
  holdRaf=requestAnimationFrame(holdLoop);
}
hold.addEventListener("pointerdown",function(e){e.preventDefault();holdT=performance.now();hold.classList.add("pressing");holdRaf=requestAnimationFrame(holdLoop);});
["pointerup","pointerleave","pointercancel"].forEach(function(ev){hold.addEventListener(ev,holdReset);});
hold.addEventListener("keydown",function(e){if(e.key==="Enter"||e.key===" "){e.preventDefault();ack();}});
hold.addEventListener("contextmenu",function(e){e.preventDefault();});

/* ---------- boutons ---------- */
$("mini").addEventListener("click",function(){dismissed=true;});
$("banner").addEventListener("click",function(){dismissed=false;});
$("son").addEventListener("click",function(){
  unlock();
  if(firstClick){firstClick=false;setTimeout(function(){updateSoundBtn();beep();},250);return;}
  soundMuted=!soundMuted; updateSoundBtn(); if(!soundMuted) beep();
});
$("test").addEventListener("click",function(){
  unlock(); testUntil=Date.now()+12000; render(last||FAKE);
});
document.addEventListener("pointerdown",unlock);
document.addEventListener("visibilitychange",function(){if(!document.hidden) wake();});

var bootTime=Date.now();
updateSoundBtn(); poll(); setInterval(poll,1000); setInterval(tick,250);
})();
</script></body></html>"""

etat_partage = {
    "etat_texte": "Demarrage...",
    "etat_classe": "arret",
    "rul_texte": "--",
    "rul_h": None,
    "vibration": 0.0,
    "alerte": False,
    "historique": [],
    "etats": [],
    "probas": [],
    "classes": CLASSES,
    "silence_restant": 0.0,
}
historique = deque(maxlen=90)
historique_etats = deque(maxlen=90)

app = Flask(__name__)
logging.getLogger("werkzeug").setLevel(logging.ERROR)


@app.route("/")
def accueil():
    return PAGE


@app.route("/api/data")
def api_data():
    etat_partage["silence_restant"] = max(0.0, silence_jusqu - time.time())
    return jsonify(etat_partage)


@app.route("/api/ack", methods=["POST"])
def api_ack():
    """Acquittement depuis le telephone : coupe aussi le buzzer physique."""
    global silence_jusqu
    silence_jusqu = time.time() + DUREE_SILENCE
    buzzer.off()
    return jsonify({"ok": True, "silence": DUREE_SILENCE})


def lancer_serveur():
    app.run(host="0.0.0.0", port=5000, threaded=True)


# =====================================
# 8. PROGRAMME PRINCIPAL
# =====================================

TAILLE_FENETRE = 628
PAS = 314
INTERVALLE_RUL = 1      # secondes entre deux mesures envoyees au modele RUL
RATIO_FIN = 20.0        # rms = 20x le rms sain  ->  RUL = 0 h (a ajuster)
PENTE_BAISSE = 0.5      # h max perdues par seconde (0.5 = 30 h/min)
PENTE_HAUSSE = 0.01     # h max regagnees par seconde


def formater_rul(rul_h, cap_h=72.0, plafond=True):
    """RUL affichee en heures (unite du modele)."""
    if plafond and rul_h >= 0.97 * cap_h:
        return f"RUL: >{cap_h:.0f} h"
    return f"RUL: {rul_h:.0f} h"


accelerations = []
gyroscopes = []

afficher("SYSTEME IA", "Chargement RUL...", "")
rul = RULEstimator(n_calib=3)   # calibration courte : 3 mesures

# Reference "moteur sain" : sauvegardee apres la premiere calibration,
# puis rechargee au demarrage (la RUL marche alors meme si le moteur demarre en anormal).
# Pour refaire la calibration : supprimer le fichier rul_baseline.json
BASELINE_FICHIER = "rul_baseline.json"
if os.path.exists(BASELINE_FICHIER):
    try:
        with open(BASELINE_FICHIER) as fb:
            rul.set_baseline(json.load(fb))
        print("Reference moteur sain rechargee :", BASELINE_FICHIER)
    except Exception as e:
        print("Reference illisible, nouvelle calibration :", e)
baseline_sauvee = rul.baseline is not None

buffer_features = []
t_dernier = time.time()
rul_texte = "RUL: ..."
rul_valeur = None
rul_lisse = None

afficher("SYSTEME IA", "Initialisation...", "")
threading.Thread(target=lancer_serveur, daemon=True).start()
print("Serveur web : http://<IP du Raspberry>:5000")
print("Surveillance du moteur demarree")

try:

    while True:

        acc, gyr = lire_capteur()
        accelerations.append(acc)
        gyroscopes.append(gyr)

        if len(accelerations) >= TAILLE_FENETRE:

            acc_std, gyr_std = calculer_features(accelerations, gyroscopes)

            prediction = modele.predict([[acc_std, gyr_std]])[0]
            probabilites = modele.predict_proba([[acc_std, gyr_std]])[0]

            print("Acceleration :", round(acc_std, 4))
            print("Gyroscope :", round(gyr_std, 4))

            # ---------- RUL ----------
            # Calibration : uniquement moteur normal. Ensuite : normal ou anormal.
            f = features_vibration(accelerations)
            if f is not None and (prediction == 1 or
                                  (prediction == 2 and rul.baseline is not None)):
                buffer_features.append(f)

            # Pendant la calibration : chaque fenetre compte (pas d'attente).
            # Ensuite : une mesure envoyee au modele toutes les INTERVALLE_RUL secondes.
            if buffer_features and (rul.baseline is None or
                                    time.time() - t_dernier >= INTERVALLE_RUL):
                t_dernier = time.time()
                snap = np.median(buffer_features, axis=0)
                buffer_features = []
                statut, rul_h = rul.update(snap)
                if rul.baseline is not None and not baseline_sauvee:
                    with open(BASELINE_FICHIER, "w") as fb:
                        json.dump([float(x) for x in rul.baseline], fb)
                    baseline_sauvee = True
                    print("Reference moteur sain sauvegardee :", BASELINE_FICHIER)
                if statut == "calibration":
                    rul_texte = "RUL: ..."
                elif statut == "chargement":
                    rul_texte = "RUL: ..."
                else:
                    # Le modele RUL (IMS) ne reagit pas toujours a ton moteur :
                    # en anormal, on borne la RUL par le rapport rms / rms sain.
                    if int(prediction) == 2 and rul.baseline is not None:
                        ratio_rms = snap[0] / rul.baseline[0]
                        # echelle logarithmique : reagit bien meme si le rapport est tres grand
                        frac = math.log(max(ratio_rms, 1.0)) / math.log(RATIO_FIN)
                        rul_borne = 72.0 * max(0.0, 1.0 - frac)
                        rul_h = min(float(rul_h), rul_borne)
                        print("rms / sain :", round(float(ratio_rms), 2))
                    # Variation lente : la RUL ne peut baisser / monter que de
                    # quelques centiemes d'heure par mesure (1 mesure = 1 s)
                    if rul_lisse is None:
                        rul_lisse = float(rul_h)
                    elif rul_h < rul_lisse:
                        rul_lisse -= min(rul_lisse - float(rul_h), PENTE_BAISSE)
                    else:
                        rul_lisse += min(float(rul_h) - rul_lisse, PENTE_HAUSSE)
                    rul_h = rul_lisse
                    rul_texte = formater_rul(rul_h, plafond=(int(prediction) != 2))
                    rul_valeur = float(rul_h)
                    print("RUL estimee (indicatif) :", rul_texte)

            # ---------- Affichage de la RUL : des que le moteur tourne ----------
            if int(prediction) == 0:
                rul_affiche, rul_val = "", None             # moteur arrete : pas de RUL
            elif rul_valeur is not None:
                rul_affiche, rul_val = rul_texte, rul_valeur  # derniere valeur connue
            elif int(prediction) == 1:
                rul_affiche, rul_val = "RUL: >72 h", 72.0   # moteur sain : plafond, tout de suite
            else:
                rul_affiche, rul_val = "RUL: ...", None     # anormal sans estimation : pas de faux >72 h

            gerer_etat(prediction, probabilites, rul_affiche)

            # ---------- Donnees pour l'application mobile ----------
            historique.append(round(float(acc_std), 3))
            historique_etats.append(int(prediction))
            noms = {0: ("MOTEUR ARRETE", "arret"),
                    1: ("MOTEUR NORMAL", "normal"),
                    2: ("ALERTE : VIBRATION ANORMALE", "anormal")}
            texte, classe_css = noms[int(prediction)]
            etat_partage["etat_texte"] = texte
            etat_partage["etat_classe"] = classe_css
            etat_partage["rul_texte"] = rul_affiche.replace("RUL: ", "")
            etat_partage["rul_h"] = rul_val
            etat_partage["vibration"] = float(acc_std)
            etat_partage["alerte"] = int(prediction) == 2
            etat_partage["historique"] = list(historique)
            etat_partage["etats"] = list(historique_etats)
            etat_partage["probas"] = [float(p) for p in probabilites]

            # Fenetre glissante
            accelerations = accelerations[PAS:]
            gyroscopes = gyroscopes[PAS:]

except KeyboardInterrupt:
    print("\nArret du programme")

finally:
    led_verte.off()
    led_rouge.off()
    buzzer.off()

    led_verte.close()
    led_rouge.close()
    buzzer.close()

    device.clear()
    bus.close()

    print("Systeme arrete proprement")

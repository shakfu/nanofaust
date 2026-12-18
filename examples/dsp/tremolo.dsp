declare name "tremolo";
import("stdfaust.lib");
tr = library("tremolo.lib");

rate = hslider("rate [unit:Hz]", 5, 0.1, 20, 0.1);
depth = hslider("depth", 0.8, 0, 1, 0.01);
process = os.sawtooth(220) * 0.2 : fi.lowpass(2, 2000) : tr.tremolo(rate, depth) <: _, _;

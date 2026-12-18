from . import adc

def raw():
    return adc.sample(adc.LIGHT)


val = raw

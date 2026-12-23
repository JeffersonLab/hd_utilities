#!/usr/bin/env python

# Tool for creating flux histograms from CCDB (ver 1.0)
# Author: Justin Stevens (jrsteven@jlab.org)

import os,sys
from ROOT import TFile,TGraph,TH1D,TF1,gRandom
import rcdb
from optparse import OptionParser
from array import array
from datetime import datetime
import pprint
import math
import MySQLdb

import ccdb
from ccdb import Directory, TypeTable, Assignment, ConstantSet

def LoadCCDB():
    sqlite_connect_str = "mysql://ccdb_user@hallddb-farm.jlab.org/ccdb"
    provider = ccdb.AlchemyProvider()                           # this class has all CCDB manipulation functions
    provider.connect(sqlite_connect_str)                        # use usual connection string to connect to database
    provider.authentication.current_user_name = "psflux_user"   # to have a name in logs

    return provider

def loadCCDBContextREST(version_id):
    dbhost = "hallddb.jlab.org"
    dbuser = 'datmon'
    dbpass = ''
    dbname = 'data_monitoring'

    conn=MySQLdb.connect(host=dbhost, user=dbuser, db=dbname)
    curs=conn.cursor()    

    cmd = "SELECT revision,ccdb_context FROM version_info WHERE version_id=%s AND data_type='recon'"
    curs.execute(cmd, [version_id])
    rows=curs.fetchall()
    return rows

def loadCCDBContextListAnalysis(runPeriod, anaVer):
    dbhost = "hallddb.jlab.org"
    dbuser = 'datmon'
    dbpass = ''
    dbname = 'data_monitoring'

    conn=MySQLdb.connect(host=dbhost, user=dbuser, db=dbname)
    curs=conn.cursor()    

    cmd = "SELECT revision,ccdb_context,parent_id,software_version FROM version_info WHERE run_period=%s AND data_type='ana' AND revision=%s ORDER BY revision DESC"
    curs.execute(cmd, [runPeriod, anaVer])
    rows=curs.fetchall()
    return rows

def getCCDBContext(run, ANALYSISVERSION):

    correctTAGM = True
    correctTAGH = True

    # special cases override the context: 
    # - new energy calibration for later analysis launches
    # - separate calibration timestamps for Spring and Summer 2020 (RunPeriod-2019-11)
    contextOverride = ""

    # get run period by run number
    runPeriod = ""
    firstEnergyRecalibAnaTAGM = 0
    firstEnergyRecalibAnaTAGH = 0
    defaultRESTversion = 999
    
    if run < 20000: 
        runPeriod = "RunPeriod-2016-02"
    elif run < 40000:
        runPeriod = "RunPeriod-2017-01"
        firstEnergyRecalibAnaTAGM = 60
        firstEnergyRecalibAnaTAGH = 70
        defaultRESTversionID = 154
    elif run < 50000:
        runPeriod = "RunPeriod-2018-01"
        firstEnergyRecalibAnaTAGM = 23
        firstEnergyRecalibAnaTAGH = 24
        defaultRESTversionID = 176
    elif run < 60000: 
        runPeriod = "RunPeriod-2018-08"
        firstEnergyRecalibAnaTAGM = 20
        firstEnergyRecalibAnaTAGH = 23
        defaultRESTversionID = 189
    elif run < 70000:
        runPeriod = "RunPeriod-2019-01"
    elif run < 72436:
        runPeriod = "RunPeriod-2019-11"
    elif run < 80000:
        runPeriod = "RunPeriod-2019-11"
        # temporary override for context until batch-dependent values are accessible
        contextOverride = "variation=default calibtime=2021-04-23-00-00-01"
    elif run < 109999:
        runPeriod = "RunPeriod-2022-05"
    elif run < 119999:
        runPeriod = "RunPeriod-2022-08"
    elif run < 129999:
        runPeriod = "RunPeriod-2023-01"
    elif run < 139999:
        runPeriod = "RunPeriod-2025-01"
    elif run < 149999:
        runPeriod = "RunPeriod-2026-03"
    elif run < 159999:
        runPeriod = "RunPeriod-2026-06"
    
    if ANALYSISVERSION < firstEnergyRecalibAnaTAGM: 
        # if analysis launch before energy recalibration, then use the default context for REST version
        contextREST = loadCCDBContextREST(defaultRESTversionID)
        RESTVERSION = contextREST[0][0]
        
        # set JANA_CALIB_CONTEXT to default context for REST version (for Analysis Launch before energy recalibration)
        context = contextREST[0][1]
        correctTAGM = False
        correctTAGH = False
        
    else: 
        # otherwise, retrieve context for Analysis Launch from datmon DB
        contextListAnalysis = loadCCDBContextListAnalysis(runPeriod,ANALYSISVERSION)
        contextREST = loadCCDBContextREST(contextListAnalysis[0][2])
        RESTVERSION = contextREST[0][0]
        
        # set JANA_CALIB_CONTEXT for Analysis Launch after energy recalibration to the context from datmon DB
        context = contextListAnalysis[0][1]
        
        # check if Analysis Launch version is before energy recalibration for TAGH
        if ANALYSISVERSION < firstEnergyRecalibAnaTAGH:
            correctTAGH = False
    
    # override JANA_CALIB_CONTEXT manually when DB is not correct
    if contextOverride != "":
        context = contextOverride

    # properly format timestamp
    startCalibTime = context.find("calibtime")
    calibTimeString = context[startCalibTime+10:-1]
    
    # energy calibration time from REST production context
    CALIBTIME_ENERGY = datetime.strptime(calibTimeString , "%Y-%m-%d-%H-%M-%S")

    return CALIBTIME_ENERGY, correctTAGM, correctTAGH, RESTVERSION

def PSAcceptance(x, par):

    min = par[1]
    max = par[2]

    if x[0] > 2.*min and x[0] < min + max:
        return par[0]*(1-2.*min/x[0])
    elif x[0] >= min + max:
        return par[0]*(2.*max/x[0] - 1)
    
    return 0.

def add_to_histogram_bin(histogram, bin_index, count, error):
    total = histogram.GetBinContent(bin_index) + count
    previous_error = histogram.GetBinError(bin_index)
    total_error = math.sqrt(previous_error*previous_error + error*error)
    histogram.SetBinContent(bin_index, total)
    histogram.SetBinError(bin_index, total_error)


def main():

    # Defaults
    RCDB_QUERY = "@is_production and @status_approved"
    RCDB_POLARIZATION = "" # AMO, PARA or PERP
    RCDB_POL_ANGLE = "" # 0, 45, 90, 135 (only 2017 and later)
    VARIATION = "default"
    CALIBTIME = datetime.now()
    RESTVERSION = 999
    ANALYSISVERSION = 999

    RCDB_QUERY_USER = RCDB_QUERY
    CALIBTIME_USER = CALIBTIME
    CALIBTIME_ENERGY = CALIBTIME
    correctTAGM = True
    correctTAGH = True

    BEGINRUN = 1
    ENDRUN = 100000000

    # Beam energy histogram defaults
    NBINS = 1000
    EMIN = 2.0
    EMAX = 12.0
    UNIFORM = False

    # Constants
    TARGETLENGTH = 29.5 # length in CM
    Navagadro = 6.02214e23 # atoms/mol
    units_g_mg = 1e-3
    units_cm2_b = 1e-24 # 1e-24 cm^2 = 1 barn

    pp = pprint.PrettyPrinter(indent=4)

    # Define command line options
    parser = OptionParser(usage = "plot_flux_ccdb.py --begin-run beginRun --end-run endRun --rest restVersion --ana analysisLaunchVersion ")
    parser.add_option("-b","--begin-run", dest="begin_run",
                     help="Starting run for output")
    parser.add_option("-e","--end-run", dest="end_run",
                     help="Ending run for output")
    parser.add_option("-p","--pol", dest="pol",
                     help="Polarization in RCDB")
    parser.add_option("-a","--angle", dest="angle",
                     help="Polarization angle in RCDB")
    parser.add_option("-n","--num-bins", dest="nbins",
		     help="Number of histogram bins")
    parser.add_option("-m","--energy-min", dest="emin",
		     help="Minimum energy for flux histogram")
    parser.add_option("-x","--energy-max", dest="emax",
                     help="Maximum energy for flux histogram")
    parser.add_option("-q","--rcdb-query", dest="rcdb_query",
                     help="RCDB query")
    parser.add_option("-t","--calib-time", dest="calib_time",
                     help="CCDB calibtime Y-M-D-h-min-s")
    parser.add_option("-u","--uniform", dest="uniform",
		     help="Uniform option")
    parser.add_option("-v","--ana-ver", dest="ana_ver",
                     help="Analysis Launch version option")
    parser.add_option("-l","--target-length", dest="length",
                     help="Target length (in cm)")

    (options, args) = parser.parse_args(sys.argv)

    if(not options.begin_run or not options.end_run):
        parser.print_help()
        sys.exit(0)

    if options.begin_run:
        BEGINRUN = int(options.begin_run)
    if options.end_run:
        ENDRUN = int(options.end_run)
    if options.pol:
        RCDB_POLARIZATION = options.pol
    if options.angle:
        RCDB_POL_ANGLE = options.angle
    if options.nbins:
        NBINS = int(options.nbins)
    if options.emin:
        EMIN = float(options.emin)
    if options.emax:
        EMAX = float(options.emax)
    if options.rcdb_query:
        RCDB_QUERY_USER = options.rcdb_query
    if options.calib_time:
        try:
            CALIBTIME_USER = datetime.strptime(options.calib_time, "%Y-%m-%d-%H-%M-%S")
        except:
            print("Calibration time format: Y-M-D-h-min-s")
            sys.exit(0)
    if options.uniform:
        UNIFORM = True
    if options.ana_ver:
        ANALYSISVERSION = int(options.ana_ver)
    if options.length:
        TARGETLENGTH = float(options.length)

    # require Analysis Launch version to be provided by user
    if ANALYSISVERSION == 999:
        print("ERROR: Analysis Launch version (-v, --ana-ver) not provided.  Try again after determining versions from Analysis Launch wiki pages:")
        print("   https://halldweb.jlab.org/wiki-private/index.php/Spring_2017_Analysis_Launch")
        quit()

    # Run-dependent defaults for RCDB query
    if RCDB_QUERY != RCDB_QUERY_USER:
        RCDB_QUERY = RCDB_QUERY_USER
    else:
        if int(options.begin_run) >= 40000 and int(options.begin_run) < 60000: 
            # 2018-01 and 2018-11 run periods 
            RCDB_QUERY = "@is_2018production and @status_approved"
        if int(options.begin_run) >= 70000 and int(options.begin_run) < 79999: 
            # 2019-11 run period
            RCDB_QUERY = "@is_dirc_production and @status_approved"
        if int(options.begin_run) >= 100000 and int(options.begin_run) < 109999:
            RCDB_QUERY = "@is_cpp_production and @status_approved"
            TARGETLENGTH = 0.03059 # 305.9 um Pb target
        if int(options.begin_run) >= 120000 and int(options.begin_run) < 139999:
            # 2023-01 and 2025-01 run periods
            RCDB_QUERY = "@is_dirc_production and @status_approved"
    
    print("RCDB quergy = " + RCDB_QUERY)

    # Get CCDB calibtime from Analysis Launch version, unless user specified a different timestamp
    if CALIBTIME_ENERGY != CALIBTIME_USER:
        CALIBTIME = CALIBTIME_USER
        CALIBTIME_ENERGY = CALIBTIME_USER
    else:
        CALIBTIME_ENERGY, correctTAGM, correctTAGH, RESTVERSION = getCCDBContext(int(options.begin_run), ANALYSISVERSION)

    # Analysis Launch versions which aren't the most recent require a fixed timestamp to retrieve their fluxes
    if RESTVERSION == 3 and (int(options.begin_run)>30000 and int(options.begin_run)<40000):
        CALIBTIME = datetime.strptime("2023-11-10-0-0-0" , "%Y-%m-%d-%H-%M-%S")

    # energy calibration time
    print("CCDB calibtime for energy to match Analysis Launch ver%02d" % (ANALYSISVERSION) + " = " + CALIBTIME_ENERGY.strftime("%Y-%m-%d-%H-%M-%S"))

    # flux calibration time
    print("CCDB calibtime for flux = " + CALIBTIME.strftime("%Y-%m-%d-%H-%M-%S"))

    # Load CCDB
    ccdb_conn = LoadCCDB()

    # Load RCDB
    rcdb_conn = None
    try:
        rcdb_conn = rcdb.RCDBProvider(os.environ.get('RCDB_CONNECTION'))
    except:
        e = sys.exc_info()[0]
        print("Could not connect to RCDB: " + str(e))
    
    # get run list
    runs = rcdb_conn.select_runs(RCDB_QUERY, BEGINRUN, ENDRUN)
    if len(runs) == 0:
        print("There are no runs matching the query \""+RCDB_QUERY +"\" between runs "+str(BEGINRUN)+" and "+str(ENDRUN))
        return

    photon_endpoint = array('d')
    tagm_tagged_flux = array('d')
    tagm_scaled_energy = array('d')
    tagh_tagged_flux = array('d')
    tagh_scaled_energy = array('d')

    if UNIFORM:
        htagged_flux = TH1D("tagged_flux_uniform", "Uniform tagged flux; Photon Beam Energy (GeV); Flux (# photons on target)", NBINS, EMIN, EMAX)
        
    htagged_fluxErr = TH1D("tagged_flux", "Tagged flux; Photon Beam Energy (GeV); Flux (# photons on target)", NBINS, EMIN, EMAX)
    htagm_fluxErr = TH1D("tagm_flux", "Tagged flux; TAGM Column; Flux", 102, 1, 103)
    htagh_fluxErr = TH1D("tagh_flux", "Tagged flux; TAGH Counter; Flux", 274, 1, 275)
    htagmE_fluxErr = TH1D("tagmE_flux", "Microscope tagged flux; Photon Beam Energy (GeV); TAGM Flux (# photons on target)", NBINS, EMIN, EMAX)
    htaghE_fluxErr = TH1D("taghE_flux", "Hodoscope tagged flux; Photon Beam Energy (GeV); TAGM Flux (# photons on target)", NBINS, EMIN, EMAX)
    
    htagged_lumiErr = htagged_fluxErr.Clone("tagged_lumi")
    htagged_lumiErr.Reset()
    htagged_lumiErr.SetTitle(
        "Tagged luminosity (pb^{-1}); Photon Beam Energy (GeV); Luminosity (pb^{-1})"
    )
    density_to_lumi = TARGETLENGTH * Navagadro * units_cm2_b * units_g_mg / 1e12
    density_shifts = {}

    # Loop over runs
    for run in runs:
        print("==%d=="%run.number)

        if RCDB_POLARIZATION == "" and RCDB_POL_ANGLE != "":
            print("ERROR: polarization angle (option -a or --angle) specified, but polarization flag (option -p or --pol) was not. ")
            print("Please rerun and specify a polarization flag (PARA or PERP) while running")
            return

        # select run conditions: AMO, PARA, and PERP and polarization angle
        if RCDB_POLARIZATION != "":
            conditions_by_name = run.get_conditions_by_name()
            conditions = run.get_conditions_by_name().keys()
            radiator_type = str(run.get_condition('radiator_type'))
            if "AMO" in RCDB_POLARIZATION:
                if 'RL' not in radiator_type and 'Al' not in radiator_type: 
                    continue
            elif run.get_condition('polarization_direction').value != RCDB_POLARIZATION:
                continue
            if RCDB_POL_ANGLE != "" and run.get_condition('polarization_angle').value != float(RCDB_POL_ANGLE):
                continue

        # update CCDB context if required (only if separate calibration timestamps within a given period)
        CALIBTIME_ENERGY_NEW, correctTAGM, correctTAGH, RESTVERSION = getCCDBContext(run.number, ANALYSISVERSION)
        if CALIBTIME_ENERGY_NEW != CALIBTIME_ENERGY:
            CALIBTIME_ENERGY = CALIBTIME_ENERGY_NEW
            print("Updating CCDB calibtime for energy starting with run %d" % run.number + " = " + CALIBTIME_ENERGY.strftime("%Y-%m-%d-%H-%M-%S"))
        
	# Set livetime scale factor
        livetime_ratio = 0.0
        try:
            livetime_assignment = ccdb_conn.get_assignment("/PHOTON_BEAM/pair_spectrometer/lumi/trig_live", run.number, VARIATION, CALIBTIME)
            livetime = livetime_assignment.constant_set.data_table
            if float(livetime[3][1]) > 0.0: # check that livetimes are non-zero
                livetime_ratio = float(livetime[0][1])/float(livetime[3][1])
            else: # if bad livetime assume ratio is 1
                livetime_ratio = 1.0
        except:
            livetime_ratio = 1.0 # default to unity if table doesn't exist
	
	# printout for livetimes different from unity
	#if livetime_ratio > 1.0 or livetime_ratio < 0.9:
	#	print livetime_ratio
	
	# Conversion factors for total flux
        converterThicknessTable = run.get_condition('polarimeter_converter') # 75 or 750 micron
        converterThickness = ""
        if converterThicknessTable:
            converterThickness = converterThicknessTable.value		

        converterLength = 0 
        if converterThickness == "Be 75um": # default is 75 um
            converterLength = 75e-6
        elif converterThickness == "Be 750um":
            converterLength = 750e-6
        elif run.number > 10633 and run.number < 10694: # no coverter in RCDB, but 75 um from logbook
            converterLength = 75e-6 
        else:
            print("Unknown converter thickness")
            sys.exit(0)

        berilliumRL = 35.28e-2 # 35.28 cm
        radiationLength = converterLength/berilliumRL;
        scale = livetime_ratio * 1./((7/9.) * radiationLength);

        try:
            photon_endpoint_assignment = ccdb_conn.get_assignment("/PHOTON_BEAM/endpoint_energy", run.number, VARIATION, CALIBTIME_ENERGY)
            photon_endpoint = photon_endpoint_assignment.constant_set.data_table

            tagm_tagged_flux_assignment = ccdb_conn.get_assignment("/PHOTON_BEAM/pair_spectrometer/lumi/tagm/tagged", run.number, VARIATION, CALIBTIME)
            tagm_tagged_flux = tagm_tagged_flux_assignment.constant_set.data_table
            tagm_scaled_energy_assignment = ccdb_conn.get_assignment("/PHOTON_BEAM/microscope/scaled_energy_range", run.number, VARIATION, CALIBTIME_ENERGY)
            tagm_scaled_energy_table = tagm_scaled_energy_assignment.constant_set.data_table
            
            tagh_tagged_flux_assignment = ccdb_conn.get_assignment("/PHOTON_BEAM/pair_spectrometer/lumi/tagh/tagged", run.number, VARIATION, CALIBTIME)
            tagh_tagged_flux = tagh_tagged_flux_assignment.constant_set.data_table
            tagh_scaled_energy_assignment = ccdb_conn.get_assignment("/PHOTON_BEAM/hodoscope/scaled_energy_range", run.number, VARIATION, CALIBTIME_ENERGY)
            tagh_scaled_energy_table = tagh_scaled_energy_assignment.constant_set.data_table
        except:
            print("Missing flux for run number = %d, contact jrsteven@jlab.org" % run.number)
            sys.exit(0)

            
        # PS acceptance correction
        fPSAcceptance = TF1("PSAcceptance", PSAcceptance, 2.0, 12.0, 3);
        
        # Get parameters from CCDB 
        PS_accept_assignment = ccdb_conn.get_assignment("/PHOTON_BEAM/pair_spectrometer/lumi/PS_accept", run.number, VARIATION, CALIBTIME)
        PS_accept = PS_accept_assignment.constant_set.data_table
        fPSAcceptance.SetParameters(float(PS_accept[0][0]), float(PS_accept[0][1]), float(PS_accept[0][2]));

        # Get corrections to tagger calib for run > 60000 (PrimEx,GlueX-II)
        photon_endpoint_calib = array('d')
        calibrated_endpoint = False
        try:
            photon_endpoint_calib_assignment = ccdb_conn.get_assignment("/PHOTON_BEAM/hodoscope/endpoint_calib", run.number, VARIATION, CALIBTIME_ENERGY)
            photon_endpoint_calib = photon_endpoint_calib_assignment.constant_set.data_table
            photon_endpoint_delta_E = float(photon_endpoint[0][0]) - float(photon_endpoint_calib[0][0])
            calibrated_endpoint = True
        except:
            if run.number > 60000:
                print("Missing endpoint calibration for run "+run.number)
                sys.exit(0)

        run_flux = htagged_fluxErr.Clone("tagged_flux_run_%d" % run.number)
        run_flux.SetDirectory(0)
        run_flux.Reset()

        # fill tagm histogram
        for tagm_flux, tagm_scaled_energy in zip(tagm_tagged_flux, tagm_scaled_energy_table):
            tagm_energy = float(photon_endpoint[0][0])*(float(tagm_scaled_energy[1])+float(tagm_scaled_energy[2]))/2.
            if calibrated_endpoint and correctTAGM:
                tagm_energy = float(photon_endpoint_calib[0][0])*(float(tagm_scaled_energy[1])+float(tagm_scaled_energy[2]))/2. + photon_endpoint_delta_E

            psAccept = fPSAcceptance.Eval(tagm_energy)
            if psAccept <= 0.0:
                continue

            if UNIFORM:
                tagm_energy_low = float(photon_endpoint[0][0])*(float(tagm_scaled_energy[1]))
                tagm_energy_high = float(photon_endpoint[0][0])*(float(tagm_scaled_energy[2]))
                if calibrated_endpoint and correctTAGM:
                    tagm_energy_low = float(photon_endpoint_calib[0][0])*(float(tagm_scaled_energy[1])) + photon_endpoint_delta_E
                    tagm_energy_high = float(photon_endpoint_calib[0][0])*(float(tagm_scaled_energy[2])) + photon_endpoint_delta_E
	
                flux = float(tagm_flux[1])
                i = 0
                while i <= flux:
                    energy = tagm_energy_low + gRandom.Uniform(tagm_energy_high-tagm_energy_low)
                    htagged_flux.Fill(energy,scale/fPSAcceptance.Eval(energy))
                    i += 1

            bin_energy = htagged_fluxErr.FindBin(tagm_energy)
            previous_bincontent = htagged_fluxErr.GetBinContent(bin_energy)
            previous_binerror = htagged_fluxErr.GetBinError(bin_energy)

            current_bincontent = float(tagm_flux[1]) * scale / psAccept
            current_binerror = float(tagm_flux[2]) * scale / psAccept
            new_bincontent = previous_bincontent + current_bincontent
            new_binerror = math.sqrt(previous_binerror*previous_binerror + current_binerror*current_binerror) 
            htagged_fluxErr.SetBinContent(bin_energy, new_bincontent)
            htagged_fluxErr.SetBinError(bin_energy, new_binerror)
            add_to_histogram_bin(
                htagmE_fluxErr, bin_energy, current_bincontent, current_binerror
            )
            add_to_histogram_bin(
                run_flux, bin_energy, current_bincontent, current_binerror
            )
            htagm_fluxErr.Fill(int(tagm_flux[0]), current_bincontent)
        
        # fill tagh histogram
        previous_energy_scaled_low = 999. # keep track of low energy bin boundry to avoid overlaps
        for tagh_flux, tagh_scaled_energy in zip(tagh_tagged_flux, tagh_scaled_energy_table):
            tagh_energy = float(photon_endpoint[0][0])*(float(tagh_scaled_energy[1])+float(tagh_scaled_energy[2]))/2.
            if calibrated_endpoint and correctTAGH:
                tagh_energy = float(photon_endpoint_calib[0][0])*(float(tagh_scaled_energy[1])+float(tagh_scaled_energy[2]))/2. + photon_endpoint_delta_E

            psAccept = fPSAcceptance.Eval(tagh_energy)
            if psAccept <= 0.0:
                continue

            if UNIFORM:
                tagh_energy_low = float(photon_endpoint[0][0])*(float(tagh_scaled_energy[1]))
                tagh_energy_high = float(photon_endpoint[0][0])*(float(tagh_scaled_energy[2]))
                if calibrated_endpoint and correctTAGH:
                    tagh_energy_low = float(photon_endpoint_calib[0][0])*(float(tagh_scaled_energy[1])) + photon_endpoint_delta_E
                    tagh_energy_high = float(photon_endpoint_calib[0][0])*(float(tagh_scaled_energy[2])) + photon_endpoint_delta_E

                if previous_energy_scaled_low < tagh_energy_high:
                    tagh_energy_high = previous_energy_scaled_low

                flux = float(tagh_flux[1])
                i = 0
                while i <= flux:
                    energy = tagh_energy_low + gRandom.Uniform(tagh_energy_high-tagh_energy_low)
                    ps_acceptance = fPSAcceptance.Eval(energy)
                    if ps_acceptance > 0:
                        htagged_flux.Fill(energy,scale/fPSAcceptance.Eval(energy))
                    i += 1
                    
                previous_energy_scaled_low = tagh_energy_low

            bin_energy = htagged_fluxErr.FindBin(tagh_energy)
            previous_bincontent = htagged_fluxErr.GetBinContent(bin_energy)
            previous_binerror = htagged_fluxErr.GetBinError(bin_energy)

            current_bincontent = float(tagh_flux[1]) * scale / psAccept
            current_binerror = float(tagh_flux[2]) * scale / psAccept
            new_bincontent = previous_bincontent + current_bincontent
            new_binerror = math.sqrt(previous_binerror*previous_binerror + current_binerror*current_binerror)
            htagged_fluxErr.SetBinContent(bin_energy, new_bincontent)
            htagged_fluxErr.SetBinError(bin_energy, new_binerror)
            add_to_histogram_bin(
                htaghE_fluxErr, bin_energy, current_bincontent, current_binerror
            )
            add_to_histogram_bin(
                run_flux, bin_energy, current_bincontent, current_binerror
            )
            htagh_fluxErr.Fill(int(tagh_flux[0]), current_bincontent)

        try:
            density_assignment = ccdb_conn.get_assignment(
                "/TARGET/density", run.number, VARIATION, CALIBTIME
            )
            density, density_err = map(float, density_assignment.constant_set.data_table[0])
        except Exception as error:
            raise RuntimeError(
                "Could not read target density for run %d: %s" % (run.number, error)
            )

        if not (0.0 < density < float("inf") and 0.0 <= density_err < float("inf")):
            raise ValueError("Invalid target density for run %d" % run.number)

        lumi_per_photon = density * density_to_lumi
        assignment_id = density_assignment.id
        if assignment_id not in density_shifts:
            density_shifts[assignment_id] = [0.0] * (NBINS + 1)
        shifts = density_shifts[assignment_id]
        for bin_energy in range(1, NBINS + 1):
            photons = run_flux.GetBinContent(bin_energy)
            photon_error = run_flux.GetBinError(bin_energy)
            add_to_histogram_bin(
                htagged_lumiErr, bin_energy,
                photons * lumi_per_photon, photon_error * lumi_per_photon,
            )
            shifts[bin_energy] += photons * density_to_lumi * density_err

    for bin_energy in range(1, NBINS + 1):
        flux_error = htagged_lumiErr.GetBinError(bin_energy)
        density_variance = 0.0
        for shifts in density_shifts.values():
            density_shift = shifts[bin_energy]
            density_variance += density_shift*density_shift
        htagged_lumiErr.SetBinError(bin_energy, math.sqrt(flux_error*flux_error + density_variance))

    # Initialize output file
    OUTPUT_FILENAME = "flux"
    if RCDB_POLARIZATION != "":
        OUTPUT_FILENAME += "_%s" % RCDB_POLARIZATION
    if RCDB_POL_ANGLE != "":
        OUTPUT_FILENAME += "_%s" % RCDB_POL_ANGLE
    OUTPUT_FILENAME += "_%d_%d_ana%02d.root" % (BEGINRUN, ENDRUN, ANALYSISVERSION)
    
    fout = TFile(OUTPUT_FILENAME, "recreate")
    if UNIFORM:
        htagged_flux.Write()
    htagged_fluxErr.Write()
    htagged_lumiErr.Write()
    htagm_fluxErr.Write()
    htagh_fluxErr.Write()
    htagmE_fluxErr.Write()
    htaghE_fluxErr.Write()
    fout.Close()
    

## main function 
if __name__ == "__main__":
    main()

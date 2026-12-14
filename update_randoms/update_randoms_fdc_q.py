# Make a new random trigger file with the FDC q updated to use the latest gain calibration for the original peakAmp

import os,sys
import hddm_s

import ccdb
from datetime import datetime,timedelta

def find_ascale(run):

        # Connect to CCDB DB
        sqlite_connect_str = os.environ["JANA_CALIB_URL"]
        #sqlite_connect_str = "mysql://ccdb_user@hallddb.jlab.org/ccdb"

        today = datetime.today() 
        date_and_time = today - timedelta(days=0)
    
        ccdb_conn = ccdb.AlchemyProvider()                        # this class has all CCDB manipulation functions
        ccdb_conn.connect(sqlite_connect_str)                     # use usual connection string to connect to database
        ccdb_conn.authentication.current_user_name = "gluex"  # to have a name in logs

        assignment = ccdb_conn.get_assignment('/FDC/digi_scales',run=run,variation="default",date_and_time=date_and_time)

        print(assignment)
        digi_scales = assignment.constant_set.data_table

        ascale = float(digi_scales[0][0])

        ccdb_conn.disconnect()
        
        return ascale    



if __name__ == "__main__":

        if len(sys.argv)  !=4:
                exit('Usage: python update_randoms_fdc_q.py <run> <original-file> <output-file>')


        run = sys.argv[1]
        inputfile = sys.argv[2]
        outputfile = sys.argv[3]
        
        if not os.path.exists(inputfile):
                exit('Could not find file '+inputfile)

        newgain = find_ascale(run)

        print("Processing run %s with new gain %f"%(run,newgain))

        fout = hddm_s.ostream(outputfile)
        fout.compression = hddm_s.k_bz2_compression

        oldgain = 0
        
        for rec in hddm_s.istream(inputfile):

                fdchits = rec.getFdcCathodeHits()
                        
                for h in fdchits:
                        old_q = float(h.q)

                        if oldgain == 0:
                                digihits = h.getFdcDigihits()
                                if len(digihits) == 0:
                                        exit("cannot extract old gain from random file")                                
                                amp = digihits[0].peakAmp
                                oldgain = old_q/amp
                                print("q",h.q,"amp",digihits[0].peakAmp, "old gain",oldgain)
                        new_q = old_q*newgain/oldgain
                        h.q = float('%.3f'%(new_q))

                fout.write(rec)
                        

		
'''
physicsEvent eventNo=2503 runNo=71402
  hitView
    forwardDC
      fdcChamber layer=1 module=1
        fdcCathodeStrip plane=3 strip=76
          fdcCathodeHit q=8.976 t=91.887
            fdcDigihit peakAmp=51
'''


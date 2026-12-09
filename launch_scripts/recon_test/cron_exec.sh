#!/bin/bash

Setup_Environment()
{
	#if you change the below, you must also change them in the jobs_recon_test.config
	export WORK_AREA=/volatile/halld/gluex/recon_test/

	# USE THE ENVIRONMENT FOR THE LATEST NIGHTLY BUILD
	source /group/halld/Software/hd_utilities/launch_scripts/recon_test/env_recon_test.sh
	export PATH=/usr/local/bin:${PATH} #because .login isn't executed, and need this path for SWIF
}

Setup_Config()
{
	RUN_PERIOD=$1
	cp $MONITORING_HOME/recon_test/jobs_recon_test.config .
	sed -i -e 's/YYYY-MM-DD/'$DATE'/g' jobs_recon_test.config       #MUST BE FIRST!!
	sed -i -e 's/YYYY-MM/'$RUN_PERIOD'/g' jobs_recon_test.config
}

Submit_Job()
{
	RUN_PERIOD=$1
	RUN_NUMBER=$2
	FILE_NUMBER=$3

	Setup_Config $RUN_PERIOD
	python $MONITORING_HOME/launch/launch.py ${WORK_AREA}/jobs_recon_test.config ${RUN_NUMBER} ${RUN_NUMBER} -f ${FILE_NUMBER} -v VERBOSE

	# pin the file to make sure it stays there for next time
	jcache pin /cache/halld/RunPeriod-${RUN_PERIOD}/rawdata/Run${RUN_NUMBER}/hd_rawdata_${RUN_NUMBER}_${FILE_NUMBER}.evio -D 14
}

######################################################### CHECK WORKFLOW ########################################################

# RETURN CODES: 0 (ok), 1 (not finished or can't reach swif), 2 (failed jobs)
Check_Workflow()
{
	local WORKFLOW_NAME=$1

	local STATUS_OUTPUT="$(swif2 status -workflow $WORKFLOW_NAME)"
	local RETURN_CODE=$?
	echo "SWIF2 Return Code = " $RETURN_CODE
	if [ $RETURN_CODE -ne 0 ]; then
		return 1
	fi

	local num_jobs_index=-1
	local num_succeeded_index=-1
	local num_problems_index=-1
	local num_canceled_index=-1
	local num_failed_index=-1
	local word_count=0

	for word in $STATUS_OUTPUT; do
		((word_count++))
		if [ "$word" = "jobs" ]; then
			num_jobs_index=$(($word_count + 2))
		fi
		if [ "$word" = "problems" ]; then
			num_problems_index=$(($word_count + 2))
		fi
		if [ "$word" = "succeeded" ]; then
			num_succeeded_index=$(($word_count + 2))
		fi
		if [ "$word" = "canceled" ]; then
			num_canceled_index=$(($word_count + 2))
		fi
		if [ "$word" = "failed" ]; then
			num_failed_index=$(($word_count + 2))
		fi
	done
	#echo $num_jobs_index $num_succeeded_index $num_problems_index

	if [ "$num_problems_index" != "-1" ]; then
		local num_problems=`echo $STATUS_OUTPUT | cut -d " " -f $num_problems_index`
		if [ "$num_problems" != "0" ]; then
			return 2
		fi
	fi

	local num_jobs=`echo $STATUS_OUTPUT | cut -d " " -f $num_jobs_index`
	local num_succeeded=`echo $STATUS_OUTPUT | cut -d " " -f $num_succeeded_index`
	local num_failed=`echo $STATUS_OUTPUT | cut -d " " -f $num_failed_index`
	local num_canceled=`echo $STATUS_OUTPUT | cut -d " " -f $num_canceled_index`
	#echo $num_jobs $num_succeeded $num_canceled

	local num_check_jobs=$((num_jobs - num_canceled - num_failed))
	#echo "new num jobs: " $num_check_jobs
	if [ "$num_check_jobs" = "$num_succeeded" ]; then
		return 0
	fi

	return 1
}

Check_Workflow_Loop()
{
	local WORKFLOW_NAME=$1
	sleep 3600  #don't check for at least 1 hour
	local sleep_length=900  #check every 15 minutes
	local max_trys=188 #give up after 48 hours
	for try_count in `seq 1 $max_trys`;
	do
		Check_Workflow $WORKFLOW_NAME
		local RETURN_CODE=$?
		echo "Sleep try_count: "$try_count", RETURN_CODE = "$RETURN_CODE

		# CHECK FOR SUCCESS
		if [ "$RETURN_CODE" -eq "0" ]; then
			return 0
		fi

		# CHECK FOR FAILED JOBS
		if [ "$RETURN_CODE" -eq "2" ]; then
			swif2 modify-jobs -workflow $WORKFLOW_NAME -ram add 2gb -problems SLURM_OUT_OF_MEMORY
			swif2 modify-jobs -workflow $WORKFLOW_NAME -time add 4h -problems SLURM_TIMEOUT
			swif2 retry-jobs -workflow $WORKFLOW_NAME -problems SWIF_SYSTEM_ERROR SWIF-USER-NON-ZERO SITE_PREP_FAIL SLURM_FAILED SITE_LAUNCH_FAIL SWIF_INPUT_FAIL SWIF_OUTPUT_FAIL SLURM_NODE_FAIL
		fi
		sleep $sleep_length  
	done

	return 1
}

########################################################### SEND EMAIL ##########################################################

Send_Email()
{
	cd /home/gluex/simple_email_list/lists/recon_test/
	echo "SENDING EMAIL"
	echo "Test Results:" >> message.txt
	echo https://halldweb.jlab.org/recon_test/$DATE/ >> message.txt
	echo "" >> message.txt
	echo "Browser:" >> message.txt
	echo https://halldweb.jlab.org/cgi-bin/data_monitoring/monitoring/recontestBrowser.py >> message.txt
	#echo "MESSAGE CONTENT:"
	#cat message.txt
	/home/gluex/simple_email_list/scripts/simple_email_list.pl
}

########################################################### SAVE LOG FILES ##########################################################

Save_Logs()
{
	RUN_PERIOD=$1
	RUN_NUMBER=$2
	FILE_NUMBER=$3

	LOG_DIR="/work/halld2/data_monitoring/RunPeriod-${RUN_PERIOD}/recon_tests/${DATE}/log/${RUN_NUMBER}"
	mkdir -p "$LOG_DIR"
	cp -p "/farm_out/gluex/recon_tests/RunPeriod-${RUN_PERIOD}/${DATE}/log/${RUN_NUMBER}/*" "$LOG_DIR/"
	echo "Copying log files for $RUN_NUMBER $FILE_NUMBER"
}

######################################################### EXECUTE SCRIPT ########################################################

# SETUP LOCAL WORK AREA
Setup_Environment
mkdir -p -m 755 ${WORK_AREA}
cd ${WORK_AREA}

# SUBMIT JOBS FOR EACH WORKFLOW (RUN# must be 6 digits, and FILE# must be 3 digits!!)
WORKFLOWS=(
	"2016-02 011529 000"
	#"2016-10 022016 000"
	"2017-01 030300 000"
	"2018-01 041510 000"
	"2018-08 051030 000"
	"2019-11 071724 000"
	"2023-01 120400 000"
	"2025-01 132000 000"
)

for WORKFLOW in "${WORKFLOWS[@]}"; do
	read -r RUN_PERIOD RUN_NUMBER FILE_NUMBER <<< "$WORKFLOW"
	Submit_Job "$RUN_PERIOD" "$RUN_NUMBER" "$FILE_NUMBER"
done

# CHECK FOR JOB SUCCESS. IF SUCCESS, SEND EMAIL
Check_Workflow_Loop recon_tests
RETURN_CODE=$?
echo "Job success return code = " $RETURN_CODE
if [ "$RETURN_CODE" -eq "0" ]; then
	Send_Email
	for WORKFLOW in "${WORKFLOWS[@]}"; do
		read -r RUN_PERIOD RUN_NUMBER FILE_NUMBER <<< "$WORKFLOW"
		Save_Logs "$RUN_PERIOD" "$RUN_NUMBER" "$FILE_NUMBER"
	done
fi

